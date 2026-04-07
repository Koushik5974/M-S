from datetime import datetime
import re

from app.utils import extract_value


def safe_cast_numeric(value):
    if value in [None, "", "NULL"]:
        return []

    if isinstance(value, (int, float)):
        return [float(value)]

    if isinstance(value, str):
        parts = re.findall(r"-?\d+\.?\d*", value)
        return [float(part) for part in parts if part]

    if isinstance(value, list):
        values = []
        for item in value:
            values.extend(safe_cast_numeric(item))
        return values

    return []


def _first_non_null(values):
    for value in values:
        if value not in [None, "", "NULL"]:
            return value
    return None


def _integer_implied(value):
    numeric_values = safe_cast_numeric(value)
    if not numeric_values:
        return None

    return int(round(round(numeric_values[0], 2) * 100))


def _get_candidate_rows(rows_by_table, source_table, driver_row=None):
    rows = rows_by_table.get(source_table, [])
    if not driver_row or not rows:
        return rows

    if driver_row in rows:
        return [driver_row]

    for join_key in ["RT_LINE_ITEM_ID", "RETAIL_TRANS_ID", "TRANSACTION_ID"]:
        driver_value = extract_value(driver_row, join_key)
        if driver_value in [None, "", "NULL"]:
            continue

        matched = [row for row in rows if extract_value(row, join_key) == driver_value]
        if matched:
            return matched

    return rows


def _build_field_context(rules, rows_by_table, driver_row=None):
    context = {}

    for rule in rules:
        candidate_rows = _get_candidate_rows(rows_by_table, rule["source_table"], driver_row)

        if not candidate_rows:
            continue

        source_name = str(rule["source_path"]).split(".")[-1]
        values = [extract_value(row, rule["source_path"]) for row in candidate_rows]
        values = [value for value in values if value not in [None, "", "NULL"]]

        if values:
            context[source_name] = values
            context[rule["source_path"]] = values

    return context


def _get_context_value(field_context, field_name):
    values = field_context.get(field_name)
    if not values and "." in field_name:
        values = field_context.get(field_name.split(".")[-1])

    if not values:
        return None

    return _first_non_null(values)


def _evaluate_condition(condition, field_context):
    normalized = " ".join(str(condition).replace("\n", " ").split())
    upper_condition = normalized.upper()

    if " OR " in upper_condition:
        parts = re.split(r"\bOR\b", normalized, flags=re.IGNORECASE)
        return any(_evaluate_condition(part.strip(), field_context) for part in parts)

    if " AND " in upper_condition:
        parts = re.split(r"\bAND\b", normalized, flags=re.IGNORECASE)
        return all(_evaluate_condition(part.strip(), field_context) for part in parts)

    is_not_null = re.match(r"ISNOTNULL\((.+?)\)", normalized, re.IGNORECASE)
    if is_not_null:
        return _get_context_value(field_context, is_not_null.group(1).strip()) not in [None, "", "NULL"]

    is_null = re.match(r"ISNULL\((.+?)\)", normalized, re.IGNORECASE)
    if is_null:
        return _get_context_value(field_context, is_null.group(1).strip()) in [None, "", "NULL"]

    in_match = re.match(r"(.+?)\s+IN\s+\((.+)\)", normalized, re.IGNORECASE)
    if in_match:
        left_value = _get_context_value(field_context, in_match.group(1).strip())
        allowed_values = [part.strip().strip("'\"") for part in in_match.group(2).split(",")]
        return str(left_value).strip() in allowed_values

    compare_match = re.match(r"(.+?)\s*(=|<>|>|<)\s*(.+)", normalized)
    if compare_match:
        left_name, operator, right_raw = compare_match.groups()
        left_value = _get_context_value(field_context, left_name.strip())
        right_value = right_raw.strip().strip("'\"")

        if right_value.upper() == "NULL":
            right_value = None

        if operator == "=":
            return str(left_value).strip() == str(right_value).strip()
        if operator == "<>":
            return str(left_value).strip() != str(right_value).strip()

        left_numbers = safe_cast_numeric(left_value)
        right_numbers = safe_cast_numeric(right_value)
        if not left_numbers or not right_numbers:
            return False

        if operator == ">":
            return left_numbers[0] > right_numbers[0]
        if operator == "<":
            return left_numbers[0] < right_numbers[0]

    if normalized:
        value = _get_context_value(field_context, normalized)
        return value not in [None, "", "NULL"]

    return False


def _resolve_branch_value(expression, field_context, default_value=None):
    expr = " ".join(str(expression).replace("\n", " ").split())
    expr_upper = expr.upper()

    if expr_upper in {"SETNULL()", "SETNULL", "NULL"}:
        return None
    if expr_upper in {"BLANK/EMPTY", "BLANK", "EMPTY"}:
        return ""

    quoted = re.match(r"^['\"](.*)['\"]$", expr)
    if quoted:
        return quoted.group(1)

    if re.fullmatch(r"-?\d+", expr):
        return int(expr)

    if re.fullmatch(r"-?\d+\.\d+", expr):
        return float(expr)

    negative_field = re.match(r"^-\((.+)\)$", expr)
    if negative_field:
        value = _get_context_value(field_context, negative_field.group(1).strip())
        numbers = safe_cast_numeric(value)
        return -numbers[0] if numbers else None

    field_value = _get_context_value(field_context, expr)
    if field_value not in [None, "", "NULL"]:
        return field_value

    return default_value


def _apply_logic(primary_value, logic, field_context):
    if not logic or str(logic).strip().upper() == "MOVE":
        return primary_value

    normalized = " ".join(str(logic).replace("\n", " ").split())
    upper_logic = normalized.upper()

    as_integer = re.match(r"ASINTEGER\((.+)\)", normalized, re.IGNORECASE)
    if as_integer:
        value = _get_context_value(field_context, as_integer.group(1).strip())
        numbers = safe_cast_numeric(value)
        return int(numbers[0]) if numbers else None

    if "DAY_OF_THE_WEEK" in upper_logic:
        date_value = primary_value
        if isinstance(date_value, str):
            date_value = date_value.replace("Z", "")
            for pattern in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
                try:
                    parsed = datetime.strptime(date_value[:19], pattern)
                    return ((parsed.weekday() + 1) % 7) + 1
                except ValueError:
                    continue
        return None

    if "AS INTEGER 2 DECIMAL PLACES IMPLIED" in upper_logic:
        return _integer_implied(primary_value)

    if "IF EXISTS THEN REMOVE DUPLICATES AT TRANSACTION LEVEL AND POPULATE ELSE ''" in upper_logic:
        unique_values = []
        for values in field_context.values():
            for value in values:
                if value not in [None, "", "NULL"] and value not in unique_values:
                    unique_values.append(value)
        return unique_values[0] if unique_values else ""

    if "THEN" in upper_logic and "ELSE" in upper_logic and "IF" in upper_logic:
        match = re.search(r"IF\s+(.+?)\s+THEN\s+(.+?)\s+ELSE\s+(.+)", normalized, re.IGNORECASE)
        if match:
            condition, true_branch, false_branch = match.groups()
            branch = true_branch if _evaluate_condition(condition, field_context) else false_branch
            value = _resolve_branch_value(branch, field_context, primary_value)
            if "AS INTEGER 2 DECIMAL PLACES IMPLIED" in upper_logic:
                return _integer_implied(value)
            return value

    return primary_value


def _evaluate_rule_group(rules, rows_by_table, driver_row=None):
    field_context = _build_field_context(rules, rows_by_table, driver_row)
    logic = _first_non_null([rule.get("transformation_logic") for rule in rules])
    transformation_types = {str(rule.get("transformation_type", "")).upper() for rule in rules}

    if "AGGREGATE" in transformation_types:
        total = 0.0
        found_value = False

        for rule in rules:
            candidate_rows = _get_candidate_rows(rows_by_table, rule["source_table"], driver_row)
            values = [extract_value(row, rule["source_path"]) for row in candidate_rows]
            numbers = []
            for value in values:
                numbers.extend(safe_cast_numeric(value))

            if not numbers:
                continue

            subtotal = sum(numbers)
            if "RETURN" in str(rule["source_table"]).upper():
                subtotal *= -1

            total += subtotal
            found_value = True

        if not found_value:
            return None

        return _apply_logic(total, logic, field_context)

    primary_values = []
    for rule in rules:
        candidate_rows = _get_candidate_rows(rows_by_table, rule["source_table"], driver_row)
        values = [extract_value(row, rule["source_path"]) for row in candidate_rows]
        primary_values.extend([value for value in values if value not in [None, "", "NULL"]])

    primary_value = _first_non_null(primary_values)
    return _apply_logic(primary_value, logic, field_context)


def _choose_driver_table(table_mapping):
    line_keys = table_mapping[table_mapping["is_key"] == "YES"]["source_table"].tolist()
    candidates = [table for table in line_keys if table]

    if not candidates:
        candidates = table_mapping["source_table"].dropna().tolist()

    frequency = {}
    for candidate in candidates:
        frequency[candidate] = frequency.get(candidate, 0) + 1

    return max(frequency, key=frequency.get) if frequency else None


def _transform_structured_transaction(rows_by_table, mapping_df):
    result = {}

    for target_table, table_mapping in mapping_df.groupby("target_table", sort=False):
        table_mapping = table_mapping.copy()
        level = table_mapping["level"].iloc[0]

        if level == "HEADER":
            output_row = {}
            for target_column, rules_group in table_mapping.groupby("target_column", sort=False):
                output_row[target_column] = _evaluate_rule_group(
                    rules_group.to_dict("records"),
                    rows_by_table,
                )
            result[target_table] = [output_row]
            continue

        driver_table = _choose_driver_table(table_mapping)
        driver_rows = rows_by_table.get(driver_table, [])
        output_rows = []

        for driver_row in driver_rows:
            output_row = {}
            for target_column, rules_group in table_mapping.groupby("target_column", sort=False):
                output_row[target_column] = _evaluate_rule_group(
                    rules_group.to_dict("records"),
                    rows_by_table,
                    driver_row=driver_row,
                )

            if any(value not in [None, "", "NULL"] for value in output_row.values()):
                output_rows.append(output_row)

        result[target_table] = output_rows

    return result


def _transform_flat_transaction(rows, mapping_df):
    result = {}

    grouped = mapping_df.groupby(["target_table", "target_column"])

    for (target_table, target_column), group in grouped:
        rules = group.to_dict("records")
        level = rules[0]["level"]

        if target_table not in result:
            result[target_table] = {
                "HEADER": {},
                "LINE": {},
            }

        table_obj = result[target_table]

        key_mappings = mapping_df[
            (mapping_df["target_table"] == target_table) &
            (mapping_df["is_key"] == "YES")
        ][["source_path", "target_column"]].drop_duplicates().to_dict("records")

        if level == "HEADER":
            header = table_obj["HEADER"]
            reference_row = rows[0] if rows else {}
            current_value = None

            for rule in rules:
                raw_value = extract_value(reference_row, rule["source_path"])
                if current_value is None:
                    current_value = raw_value
                current_value = _apply_logic(current_value, rule["transformation_logic"], {rule["source_path"]: [raw_value]})

            header[target_column] = current_value

            for key_mapping in key_mappings:
                if key_mapping["target_column"] not in header:
                    value = extract_value(reference_row, key_mapping["source_path"])
                    if value not in [None, "", "NULL"]:
                        header[key_mapping["target_column"]] = str(value)

        elif level == "LINE":
            line_dict = {}

            for row in rows:
                key_parts = []
                key_data = {}

                for key_mapping in key_mappings:
                    value = extract_value(row, key_mapping["source_path"])
                    value = str(value) if value not in [None, "", "NULL"] else "NULL"
                    key_parts.append(value)
                    key_data[key_mapping["target_column"]] = value

                unique_key = "|".join(key_parts)
                output_row = line_dict.setdefault(unique_key, dict(key_data))

                current_value = None
                field_context = {}
                for rule in rules:
                    raw_value = extract_value(row, rule["source_path"])
                    field_context[rule["source_path"]] = [raw_value]
                    field_context[str(rule["source_path"]).split(".")[-1]] = [raw_value]
                    if current_value is None and raw_value not in [None, "", "NULL"]:
                        current_value = raw_value

                output_row[target_column] = _apply_logic(current_value, rules[0]["transformation_logic"], field_context)

            table_obj["LINE"] = line_dict

    final_result = {}
    for table, data in result.items():
        rows_list = []
        if data["HEADER"]:
            rows_list.append(data["HEADER"])
        if data["LINE"]:
            rows_list.extend(list(data["LINE"].values()))
        final_result[table] = rows_list

    return final_result


def transform_transaction(rows, mapping_df):
    if isinstance(rows, dict):
        return _transform_structured_transaction(rows, mapping_df)

    return _transform_flat_transaction(rows, mapping_df)
