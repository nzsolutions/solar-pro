import json
import math
import re


_CHECK_TYPE_LABELS = {
    'text': 'Text',
    'short_text': 'Short Text',
    'long_text': 'Long Text',
    'number': 'Number',
    'ok_nok': 'OK / NOK',
    'visual': 'Visual Check',
    'yes_no': 'Yes / No',
    'dropdown': 'Dropdown',
    'multiple_choice': 'Multiple Choice',
}


def get_check_type_label(q_type):
    key = (q_type or 'text').strip().lower()
    if key in _CHECK_TYPE_LABELS:
        return _CHECK_TYPE_LABELS[key]
    return key.replace('_', ' ').title()


def _to_float(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        return num if math.isfinite(num) else None

    val_str = str(val).strip()
    if not val_str:
        return None

    # Allow standalone numeric values or numbers followed by a unit (e.g., "82 °C", "350 V")
    match = re.match(r'^([+-]?(?:\d+(?:\.\d+)?|\.\d+))(?:\s*(?:[^\d.\-+\s].*))?$', val_str)
    if not match:
        return None
    try:
        num = float(match.group(1))
        return num if math.isfinite(num) else None
    except (ValueError, TypeError):
        return None


def _normalize_operator(operator, q_type='text'):
    op = (operator or '').strip().lower()
    q_type_norm = (q_type or 'text').strip().lower()

    if op in ('none', 'off', 'disabled'):
        return 'none'

    if q_type_norm == 'number':
        if op in ('>=', 'gte', 'greater_than_or_equal'):
            return '>='
        if op in ('<=', 'lte', 'less_than_or_equal'):
            return '<='
        if op in ('>', 'gt', 'greater_than'):
            return '>'
        if op in ('<', 'lt', 'less_than'):
            return '<'
        if op in ('==', '=', 'eq', 'equals', 'exact'):
            return '=='
        if op in ('!=', '<>', 'neq', 'not_equals'):
            return '!='
        return 'none'

    if op in ('', 'exact', 'equals', '==', '=', 'eq'):
        return 'equals'
    if op in ('not_equals', '!=', '<>', 'neq'):
        return 'not_equals'
    if op in ('contains', 'includes', 'contain'):
        return 'contains'
    return 'equals'


def check_single_condition(submitted_val, operator, flag_val, q_type='text'):
    """
    Evaluates whether a single submitted value matches a flag condition.
    Returns: bool (True if flagged)
    """
    if submitted_val is None or str(submitted_val).strip() == '':
        return False
    if flag_val is None or str(flag_val).strip() == '':
        return False

    q_type_norm = (q_type or 'text').strip().lower()
    op = _normalize_operator(operator, q_type_norm)

    if op == 'none':
        return False

    if q_type_norm == 'number':
        num_s = _to_float(submitted_val)
        num_f = _to_float(flag_val)
        if num_s is None or num_f is None:
            return False
        if op == '>=':
            return num_s >= num_f
        if op == '<=':
            return num_s <= num_f
        if op == '>':
            return num_s > num_f
        if op == '<':
            return num_s < num_f
        if op == '==':
            return num_s == num_f
        if op == '!=':
            return num_s != num_f
        return False

    # Text / Choice / OK-NOK / Visual checkpoints: strict non-numeric string matching
    s_str = str(submitted_val).strip()
    f_str = str(flag_val).strip()

    if op == 'equals':
        return s_str.casefold() == f_str.casefold()
    if op == 'not_equals':
        return s_str.casefold() != f_str.casefold()
    if op == 'contains':
        return f_str.casefold() in s_str.casefold()

    return False


def format_condition_description(operator, flag_val, q_type='text'):
    q_type_norm = (q_type or 'text').strip().lower()
    op = _normalize_operator(operator, q_type_norm)

    if q_type_norm == 'number':
        if op == '>=':
            return f">= {flag_val}"
        if op == '<=':
            return f"<= {flag_val}"
        if op == '>':
            return f"> {flag_val}"
        if op == '<':
            return f"< {flag_val}"
        if op == '==':
            return f"== {flag_val}"
        if op == '!=':
            return f"!= {flag_val}"
        return 'None'

    if op == 'not_equals':
        return f"!= {flag_val}"
    if op == 'contains':
        return f'Contains "{flag_val}"'
    return 'Exact Match'


def _parse_json_dict(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _extract_schema_metadata_and_rules(form_schema):
    """
    Collects checkpoint metadata from form_schema['sections'] and active flag rules
    from both row-level configurations and legacy form_schema['flags'].
    """
    meta_by_id = {}
    meta_by_sec_name = {}
    meta_by_name = {}

    rules = []
    seen_rule_keys = set()
    disabled_keys = set()

    sections = form_schema.get('sections', [])
    if isinstance(sections, list):
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            sec_name = (sec.get('name') or '').strip()
            sec_low = sec_name.lower()
            for r in sec.get('rows', []) or []:
                if not isinstance(r, dict):
                    continue
                cp_id = str(r.get('id')).strip() if r.get('id') is not None and str(r.get('id')).strip() != '' else ''
                cp_name = (r.get('name') or r.get('label') or '').strip()
                if not cp_name and not cp_id:
                    continue
                cp_type = (r.get('type') or 'text').strip().lower()
                cp_unit = (r.get('unit') or '').strip()

                meta = {
                    'checkpoint_id': cp_id,
                    'section': sec_name,
                    'question': cp_name,
                    'question_type': cp_type,
                    'unit': cp_unit,
                }
                if cp_id:
                    meta_by_id[cp_id] = meta
                if sec_low and cp_name:
                    meta_by_sec_name[(sec_low, cp_name.lower())] = meta
                if cp_name:
                    meta_by_name.setdefault(cp_name.lower(), meta)

                raw_flag_val = r.get('flag_value')
                raw_flag_cond = r.get('flag_condition')
                norm_cond = _normalize_operator(raw_flag_cond, cp_type)

                rule_key = f"id:{cp_id}" if cp_id else f"sn:{sec_low}|{cp_name.lower()}"
                if cp_type == 'number' and norm_cond == 'none':
                    disabled_keys.add(rule_key)
                    continue
                if raw_flag_cond is not None and str(raw_flag_cond).strip().lower() == 'none':
                    disabled_keys.add(rule_key)
                    continue

                if raw_flag_val is not None and str(raw_flag_val).strip() != '':
                    val_str = str(raw_flag_val).strip()
                    if cp_type == 'number' and _to_float(val_str) is None:
                        continue
                    rules.append({
                        'rule_key': rule_key,
                        'checkpoint_id': cp_id,
                        'section': sec_name,
                        'question': cp_name,
                        'question_type': cp_type,
                        'unit': cp_unit,
                        'operator': norm_cond,
                        'value': val_str,
                    })
                    seen_rule_keys.add(rule_key)

    flags = form_schema.get('flags', [])
    if isinstance(flags, list):
        for flag in flags:
            if not isinstance(flag, dict):
                continue
            cp_id = str(flag.get('checkpoint_id')).strip() if flag.get('checkpoint_id') is not None and str(flag.get('checkpoint_id')).strip() != '' else ''
            q_name = (flag.get('question') or flag.get('name') or '').strip()
            sec_name = (flag.get('section') or '').strip()
            if not q_name and not cp_id:
                continue

            meta = None
            if cp_id and cp_id in meta_by_id:
                meta = meta_by_id[cp_id]
            elif sec_name and q_name and (sec_name.lower(), q_name.lower()) in meta_by_sec_name:
                meta = meta_by_sec_name[(sec_name.lower(), q_name.lower())]
            elif q_name and q_name.lower() in meta_by_name:
                meta = meta_by_name[q_name.lower()]

            resolved_id = cp_id or (meta['checkpoint_id'] if meta else '')
            resolved_sec = sec_name or (meta['section'] if meta else '')
            resolved_q = q_name or (meta['question'] if meta else '')
            resolved_type = (meta['question_type'] if meta else (flag.get('question_type') or 'text')).strip().lower()
            resolved_unit = (meta['unit'] if meta else (flag.get('unit') or '')).strip()

            rule_key = f"id:{resolved_id}" if resolved_id else f"sn:{resolved_sec.lower()}|{resolved_q.lower()}"
            if rule_key in disabled_keys or rule_key in seen_rule_keys:
                continue

            raw_val = flag.get('value', '')
            if raw_val is None or str(raw_val).strip() == '':
                continue
            val_str = str(raw_val).strip()
            op = _normalize_operator(flag.get('operator'), resolved_type)
            if op == 'none':
                continue
            if resolved_type == 'number' and _to_float(val_str) is None:
                continue

            rules.append({
                'rule_key': rule_key,
                'checkpoint_id': resolved_id,
                'section': resolved_sec,
                'question': resolved_q,
                'question_type': resolved_type,
                'unit': resolved_unit,
                'operator': op,
                'value': val_str,
            })

    return rules, meta_by_id, meta_by_sec_name, meta_by_name


def evaluate_form_submission(form_schema, submission_data):
    """
    Evaluates submitted answers against configured flags in form_schema.
    Returns:
        (is_flagged: bool, flagged_details: list of dicts)
    """
    form_schema = _parse_json_dict(form_schema)
    if not form_schema:
        return False, []

    submission_data = _parse_json_dict(submission_data)
    if not submission_data:
        return False, []

    rules, _, _, _ = _extract_schema_metadata_and_rules(form_schema)
    if not rules:
        return False, []

    rules_by_id = {}
    rules_by_sec_name = {}
    rules_by_name = {}
    for rule in rules:
        if rule['checkpoint_id']:
            rules_by_id.setdefault(rule['checkpoint_id'], []).append(rule)
        if rule['section'] and rule['question']:
            rules_by_sec_name.setdefault((rule['section'].lower(), rule['question'].lower()), []).append(rule)
        if rule['question']:
            rules_by_name.setdefault(rule['question'].lower(), []).append(rule)

    # Accumulate unique matches per rule (checkpoint) to prevent duplicate flag records
    flagged_by_rule = {}

    def record_trigger(rule, val_str, col_name=''):
        rk = rule['rule_key']
        entry = flagged_by_rule.get(rk)
        if entry is None:
            entry = {
                'rule': rule,
                'matches': [],
                'seen_col_vals': set(),
            }
            flagged_by_rule[rk] = entry
        cv_key = (col_name.strip(), val_str)
        if cv_key not in entry['seen_col_vals']:
            entry['seen_col_vals'].add(cv_key)
            entry['matches'].append(cv_key)

    def evaluate_answer_dict(matching_rules, answers_dict):
        for col_name, val in answers_dict.items():
            col_clean = str(col_name).strip() if col_name is not None else ''
            if col_clean.lower() == 'flag':
                continue
            if val is None or str(val).strip() == '':
                continue
            val_str = str(val).strip()
            for rule in matching_rules:
                if check_single_condition(val_str, rule['operator'], rule['value'], rule['question_type']):
                    record_trigger(rule, val_str, col_clean)

    # 1. Matrix format: submission_data.get('sections', []) -> rows -> answers
    sections = submission_data.get('sections', [])
    if isinstance(sections, list):
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            sec_name = (sec.get('name') or '').strip()
            sec_low = sec_name.lower()
            rows = sec.get('rows', [])
            if not isinstance(rows, list):
                continue
            for r in rows:
                if not isinstance(r, dict):
                    continue
                r_id = str(r.get('id') or r.get('checkpoint_id') or '').strip()
                r_name = (r.get('name') or r.get('label') or '').strip()
                r_name_low = r_name.lower()

                matching_rules = []
                if r_id and r_id in rules_by_id:
                    matching_rules = rules_by_id[r_id]
                elif sec_low and r_name_low and (sec_low, r_name_low) in rules_by_sec_name:
                    matching_rules = rules_by_sec_name[(sec_low, r_name_low)]
                elif r_name_low and r_name_low in rules_by_name:
                    matching_rules = [
                        rl for rl in rules_by_name[r_name_low]
                        if not sec_low or not rl['section'] or rl['section'].lower() == sec_low
                    ]

                if not matching_rules:
                    continue

                answers = r.get('answers')
                if answers is None:
                    answers = r.get('values')
                if answers is None and ('value' in r or 'answer' in r):
                    answers = r.get('value') if 'value' in r else r.get('answer')

                if isinstance(answers, dict):
                    evaluate_answer_dict(matching_rules, answers)
                elif answers is not None and str(answers).strip() != '':
                    val_str = str(answers).strip()
                    for rule in matching_rules:
                        if check_single_condition(val_str, rule['operator'], rule['value'], rule['question_type']):
                            record_trigger(rule, val_str, '')

    # 2. Flat formats: values, fields, answers, inspection_details, or top-level keys
    flat_sources = []
    for key in ('values', 'fields', 'answers', 'inspection_details'):
        sub_part = submission_data.get(key)
        if isinstance(sub_part, dict):
            flat_sources.append(sub_part)

    reserved_keys = {
        'sections', 'columns', 'photo_evidence', 'gps_coordinates', 'timestamps',
        'values', 'fields', 'answers', 'inspection_details', 'field_photos',
        'raw_data', 'form_id', 'form_name'
    }
    top_level = {k: v for k, v in submission_data.items() if k not in reserved_keys}
    if top_level:
        flat_sources.append(top_level)

    for source_dict in flat_sources:
        for k, val in source_dict.items():
            if val is None:
                continue
            k_clean = str(k).strip()
            if not k_clean:
                continue

            col_hint = ''
            lookup_key = k_clean
            if '|' in k_clean:
                parts = k_clean.split('|', 1)
                lookup_key = parts[0].strip()
                col_hint = parts[1].strip()

            matching_rules = []
            if lookup_key in rules_by_id:
                matching_rules = rules_by_id[lookup_key]
            elif lookup_key.lower() in rules_by_name:
                matching_rules = rules_by_name[lookup_key.lower()]

            if not matching_rules:
                continue

            if isinstance(val, dict):
                evaluate_answer_dict(matching_rules, val)
            elif str(val).strip() != '':
                val_str = str(val).strip()
                for rule in matching_rules:
                    if check_single_condition(val_str, rule['operator'], rule['value'], rule['question_type']):
                        record_trigger(rule, val_str, col_hint)

    flagged_details = []
    for idx, entry in enumerate(flagged_by_rule.values(), start=1):
        rule = entry['rule']
        matches = entry['matches']
        distinct_vals = list(dict.fromkeys(v for _, v in matches))
        if len(distinct_vals) == 1:
            emp_display = distinct_vals[0]
        else:
            emp_display = ", ".join(f"{v} ({c})" if c else v for c, v in matches)

        first_col = matches[0][0] if matches else ''
        cond_desc = format_condition_description(rule['operator'], rule['value'], rule['question_type'])

        flagged_details.append({
            'sr_no': idx,
            'checkpoint_id': rule['checkpoint_id'],
            'section': rule['section'],
            'checkpoint': rule['question'],
            'check_type': rule['question_type'],
            'check_type_label': get_check_type_label(rule['question_type']),
            'unit': rule['unit'],
            'admin_flag_value': rule['value'],
            'condition': cond_desc,
            'employee_value': emp_display,
            'columns': [c for c, _ in matches if c],
            'status': 'Flag Triggered',
            # Backward-compatible keys used by Form Submissions modal
            'question': f"{rule['question']} ({first_col})" if first_col else rule['question'],
            'answer': emp_display,
            'flag_condition': cond_desc,
        })

    return len(flagged_details) > 0, flagged_details


def get_instance_flag_details(instance):
    """
    Returns normalized list of triggered flag checkpoint dicts for a ProjectActivityInstance,
    strictly scoped to instance.form_submission for that exact activity occurrence.
    """
    sub = getattr(instance, 'form_submission', None)
    if not sub or not getattr(sub, 'is_flagged', False):
        return []

    raw_details = getattr(sub, 'flagged_details', None) or []
    if not isinstance(raw_details, list) or len(raw_details) == 0:
        return []

    form_obj = None
    if getattr(instance, 'project_activity', None):
        form_obj = getattr(instance.project_activity, 'form', None)
    form_schema = _parse_json_dict(form_obj.form_schema) if form_obj else {}
    rules, meta_by_id, meta_by_sec_name, meta_by_name = _extract_schema_metadata_and_rules(form_schema)
    rules_by_id = {r['checkpoint_id']: r for r in rules if r['checkpoint_id']}
    rules_by_sec_name = {(r['section'].lower(), r['question'].lower()): r for r in rules if r['section'] and r['question']}
    rules_by_name = {r['question'].lower(): r for r in rules if r['question']}

    normalized = []
    seen_items = set()

    for item in raw_details:
        if not isinstance(item, dict):
            continue

        cp_id = str(item.get('checkpoint_id') or '').strip()
        sec_name = (item.get('section') or '').strip()
        cp_name = (item.get('checkpoint') or '').strip()
        if not cp_name:
            raw_q = (item.get('question') or '').strip()
            cp_name = re.sub(r'\s*\([^)]*\)\s*$', '', raw_q).strip() or raw_q

        meta = None
        if cp_id and cp_id in meta_by_id:
            meta = meta_by_id[cp_id]
        elif sec_name and cp_name and (sec_name.lower(), cp_name.lower()) in meta_by_sec_name:
            meta = meta_by_sec_name[(sec_name.lower(), cp_name.lower())]
        elif cp_name and cp_name.lower() in meta_by_name:
            meta = meta_by_name[cp_name.lower()]

        rule = None
        if cp_id and cp_id in rules_by_id:
            rule = rules_by_id[cp_id]
        elif sec_name and cp_name and (sec_name.lower(), cp_name.lower()) in rules_by_sec_name:
            rule = rules_by_sec_name[(sec_name.lower(), cp_name.lower())]
        elif cp_name and cp_name.lower() in rules_by_name:
            rule = rules_by_name[cp_name.lower()]

        resolved_sec = sec_name or (meta['section'] if meta else (rule['section'] if rule else ''))
        resolved_cp = cp_name or (meta['question'] if meta else (rule['question'] if rule else '—'))
        resolved_type = (item.get('check_type') or (meta['question_type'] if meta else (rule['question_type'] if rule else 'text'))).strip().lower()
        resolved_unit = (item.get('unit') or (meta['unit'] if meta else (rule['unit'] if rule else ''))).strip()

        raw_cond = item.get('condition') or item.get('flag_condition') or ''
        admin_val = item.get('admin_flag_value')
        if admin_val is None or str(admin_val).strip() == '':
            if rule and rule.get('value') is not None:
                admin_val = rule['value']
            elif raw_cond:
                m_eq = re.match(r'^Equals\s+"(.*)"$', str(raw_cond).strip(), re.IGNORECASE)
                m_op = re.match(r'^(?:>=|<=|>|<|!=)\s*(.+)$', str(raw_cond).strip())
                if m_eq:
                    admin_val = m_eq.group(1)
                elif m_op:
                    admin_val = m_op.group(1)
                else:
                    admin_val = raw_cond
            else:
                admin_val = '—'

        if item.get('condition'):
            cond_label = item['condition']
        elif resolved_type != 'number' and str(raw_cond).lower().startswith('equals'):
            cond_label = 'Exact Match'
        elif raw_cond:
            cond_label = raw_cond
        elif rule:
            cond_label = format_condition_description(rule['operator'], admin_val, resolved_type)
        else:
            cond_label = 'Exact Match'

        emp_val = item.get('employee_value')
        if emp_val is None or str(emp_val).strip() == '':
            emp_val = item.get('answer', '—')

        dedup_key = cp_id or f"{resolved_sec.lower()}|{resolved_cp.lower()}"
        if dedup_key in seen_items:
            continue
        seen_items.add(dedup_key)

        normalized.append({
            'sr_no': len(normalized) + 1,
            'checkpoint_id': cp_id,
            'section': resolved_sec or '—',
            'checkpoint': resolved_cp,
            'check_type': resolved_type,
            'check_type_label': item.get('check_type_label') or get_check_type_label(resolved_type),
            'unit': resolved_unit or '—',
            'admin_flag_value': str(admin_val),
            'condition': cond_label,
            'employee_value': str(emp_val),
            'status': item.get('status') or 'Flag Triggered',
        })

    return normalized
