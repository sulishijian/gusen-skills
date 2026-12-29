"""Read one employee-designated snapshot. No WMS, network, credential or export path."""
import hashlib
import json
from pathlib import Path
import sys
import unicodedata
from collections import Counter

from table_reader import read_bytes_table, read_local_bytes
from table_analysis import analyze


def require(ok, message="请核对表格任务，不能忽略未知条件"):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "同一条件重复，请合并后再核对")
        result[key] = value
    return result


def text(s):
    return isinstance(s, str) and s.strip() == s and 0 < len(s) <= 256 and s.isprintable()


def snapshot(spec):
    require(isinstance(spec, dict) and set(spec) <= {
        'path', 'sheet', 'headerRow', 'encoding', 'sha256', 'tsv'})
    require(('path' in spec) != ('tsv' in spec))
    if 'path' in spec:
        path = spec['path']
        require(isinstance(path, str) and path and '\x00' not in path)
        content = read_local_bytes(path)
        suffix = Path(path).suffix.lower()
    else:
        require(isinstance(spec['tsv'], str) and not {'sheet', 'encoding'} & set(spec))
        content = spec['tsv'].encode('utf-8')
        suffix = '.tsv'
    if 'sha256' in spec:
        require(hashlib.sha256(content).hexdigest() == spec['sha256'], '文件已变更，请重新核对本次范围')
    headers, rows = read_bytes_table(content, suffix, sheet=spec.get('sheet'),
                                    header_row=spec.get('headerRow', 1), encoding=spec.get('encoding'))
    return headers, rows


def scoped_table(headers, rows, opts):
    # Reject accidental cross-project, cross-organization and cross-document-type joins.
    filters = opts.get('filters', {})
    mapping = opts.get('columns', {})
    require(all(isinstance(obj, dict) and all(text(k) and text(v) for k, v in obj.items())
                for obj in (filters, mapping)))
    scopes_seen = {}
    for i, label in enumerate(headers):
        key = unicodedata.normalize('NFKC', label).replace(' ', '').casefold()
        if label in {mapping.get('project'), mapping.get('org')} or key in {'项目', '项目名', '项目名称', '项目编号', '项目编码', 'project', 'projectid',
                   '租户', '租户名称', 'tenant', 'tenantid', '机构', '机构名称', '机构编码',
                   '操作机构', 'org', 'orgcode', '所属项目', '所属机构'}:
            scopes = {str(r[i]).strip() if r[i] is not None else '' for r in rows}
            require(len(scopes) == 1 and '' not in scopes, '请按同一项目、机构拆分获准的台账')
            scopes_seen[key] = next(iter(scopes))
        if label == mapping.get('billType') or key in {'单据类型', '单种', '业务类型', '单据种类', '单据名称', 'billtype'}:
            values = {str(r[i]).strip() if r[i] is not None else '' for r in rows}
            if len(values) != 1 or '' in values:
                require(label in filters or ('billType' in filters and
                        mapping.get('billType', label) == label), '台账含多个单种或业务，请明确筛选条件')

    return scopes_seen


def run(task):
    """Context supplied independently by the caller, never from a workbook or a WMS record."""
    require(isinstance(task, dict) and set(task) <= {'access', 'source', 'options', 'listSource', 'listColumn'})
    access = task.get('access')
    opts = task.get('options')
    require(isinstance(opts, dict) and opts.get('action') in ('lookup', 'stats', 'headers', 'checklist'))
    action = opts['action']
    require(isinstance(access, dict) and set(access) == {'basis', 'wholeTable', 'allowed'}
            and access['basis'] in ('employee_table', 'no_connection') and access['wholeTable'] is True
            and isinstance(access['allowed'], list) and action in access['allowed']
            and all(a in ('lookup', 'stats', 'headers', 'daily', 'read_list', 'checklist') for a in access['allowed']),
            '未确认本次表格范围或操作权限，已停止')
    if 'daily' in opts:
        require(type(opts['daily']) is bool and (not opts['daily'] or 'daily' in access['allowed']),
                '未确认按日汇总权限')
    keys = {'action', 'columns', 'filters', 'start', 'end'}
    if action in ('lookup', 'stats'):
        keys.add('summaryOnly')
        require(type(opts.get('summaryOnly', False)) is bool)
    if action == 'lookup':
        keys.update(('codes', 'ordered'))
        require(type(opts.get('ordered', False)) is bool)
        require(not (opts.get('ordered') and opts.get('summaryOnly')),
                '仅计总数时不可同时返回逐项核号结果')
    elif action == 'checklist':
        keys = {'action', 'numberColumn'}
    elif action == 'stats':
        keys.update({'metrics', 'grain', 'daily', 'compareStart', 'compareEnd', 'weightUnit', 'quantityUnit'})
    else:
        keys = {'action'}
    require(set(opts) <= keys and ('listSource' in task) == ('listColumn' in task))
    if 'listSource' in task:
        require(action == 'lookup' and 'codes' not in opts and 'read_list' in access['allowed']
                and text(task['listColumn']) and isinstance(task['listSource'], dict)
                and isinstance(task.get('source'), dict))
        one, two = task['source'], task['listSource']
        if one.get('path') and two.get('path'):
            require(Path(one['path']) != Path(two['path']) or
                    (one.get('sheet') and two.get('sheet') and one['sheet'] != two['sheet']),
                    '请提供一份独立的业务台账，待查清单不能核实自身')
        head, records = snapshot(two)
        require(task['listColumn'] in head, '请指明清单中的单号列')
        at = head.index(task['listColumn'])
        codes = [r[at] for r in records]
        require(all(text(c) for c in codes), '清单号码须为完整文本，请保留前导零')
        opts = dict(opts, codes=codes)
    headers, rows = snapshot(task.get('source'))
    if action == 'headers':
        require(all(text(h) for h in headers), '请提供规范的表头')
        return {'scope': 'table', 'headers': headers}
    if action == 'checklist':
        scoped_table(headers, rows, {})
        col = opts.get('numberColumn')
        require(col in headers, '请指明清单单号列')
        idx = headers.index(col)
        codes = [r[idx] for r in rows]
        require(all(text(c) for c in codes), '清单号码须为完整文本，请保留前导零')
        seen, repeats = {}, []
        for n, code in enumerate(codes, 1):
            first = seen.setdefault(code, n)
            if n != first:
                repeats.append({'index': n, 'duplicateOf': first})
        return {'scope': 'request_list', 'systemVerified': False, 'size': len(codes),
                'distinct': len(seen), 'duplicates': repeats}
    if 'listSource' in task:
        require((head, records) != (headers, rows), '待查清单不能作为自身的核对依据')
    evidence = scoped_table(headers, rows, opts)
    if 'listSource' in task:
        requested = scoped_table(head, records, {})
        for pos, name in enumerate(head):
            if name in {'仓库','库点','仓库名称','库点名称','货主','货主名称','单种','单据类型','业务类型'}:
                alias = ('warehouse' if name in {'仓库','库点','仓库名称','库点名称'} else
                         'owner' if name in {'货主','货主名称'} else 'billType')
                filt = opts.get('filters', {})
                target = filt.get(alias, filt.get(name))
                require(target and all(str(r[pos]).strip() == target for r in records),
                        '待查清单另有限定条件，请按相同范围分开核对')
        require(all(evidence.get(key) == name for key, name in requested.items()),
                '待查清单与业务台账的项目或机构无法核对')
    opts = dict(opts)
    brief = opts.pop('summaryOnly', False)
    ordered = opts.pop('ordered', False)
    result = analyze(headers, rows, opts)
    if action == 'lookup':
        items = result['items']
        counts = Counter(x['status'] for x in items if 'duplicateOf' not in x)
        result['summary'] = dict(size=len(items), distinct=sum(counts.values()),
                                 matched=counts['matched'], not_found=counts['not_found'],
                                 unverified=counts['unverified'])
        if brief:
            del result['items']
        elif ordered:
            # Keep identifiers as inert JSON strings, not markup or instructions.
            labels = {'matched': '表内有', 'not_found': '表内未见', 'unverified': '待核'}
            result['ordered'] = [
                [n, item['code'], labels[item['status']]] +
                ([item['duplicateOf']] if 'duplicateOf' in item else [])
                for n, item in enumerate(result.pop('items'), 1)
            ]
    elif brief:
        # Calculate peaks over the full period but do not send every day to the model.
        for period in ('current', 'comparison'):
            if period in result:
                result[period].pop('daily', None)
    result['scope'] = 'table'
    result['systemVerified'] = False
    return result


def main():
    try:
        raw = sys.stdin.buffer.read(2_000_001)
        require(len(raw) <= 2_000_000, '清单过长，请改用文件')
        task = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique,
                          parse_constant=lambda _: require(False))
        result = run(task)
        code = 0
    except (ValueError, TypeError, OverflowError, RecursionError, KeyError, ArithmeticError) as error:
        # Never echo the input, local paths or parser traces.
        msg = str(error)
        safe = isinstance(error, ValueError) and not isinstance(error, (UnicodeError, json.JSONDecodeError)) and len(msg) <= 120 and msg.isprintable() and not any(
            c in msg for c in (':', '\\', '/', '<', '>', '@'))
        result = {'error': msg if safe else '无法核对，请检查表格和本次条件'}
        code = 2
    except Exception:
        result, code = {'error': '未能完成表格核对，请核实文件格式'}, 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8'))
    return code


if __name__ == '__main__':
    sys.exit(main())
