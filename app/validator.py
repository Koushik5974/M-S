def normalize(val, column_name=None):

    if val in [None, "", "NULL", "NONE"]:
        return None

    col = column_name.upper() if column_name else ""

    # ================= DATE =================
    if "DATE" in col:
        val = str(val).strip()

        # remove time part if exists
        if " " in val:
            val = val.split(" ")[0]

        return val

    # ================= TIME =================
    if "TIME" in col:
        return str(val).strip()

    # ================= NUMERIC =================
    try:
        return round(float(val), 2)
    except:
        pass

    # ================= STRING =================
    return str(val).strip()
def build_dynamic_key(row, key_columns):
    return "|".join([
        str(row.get(col, "NULL")).strip()
        if row.get(col) not in [None, "", "NULL"] else "NULL"
        for col in key_columns
    ])


def index_target_data(target_data, mapping_df):
    indexed = {}

    for table, rows in target_data.items():

        table_keys = mapping_df[
            (mapping_df["target_table"] == table) &
            (mapping_df["is_key"] == "YES")
        ]["target_column"].tolist()

        table_keys = list(dict.fromkeys(table_keys))

        table_index = {}

        for row in rows:
            key = build_dynamic_key(row, table_keys)

            if key not in table_index:
                table_index[key] = []

            table_index[key].append(row)

        indexed[table] = table_index

    return indexed


def validate_data(expected_data, target_index, mapping_df):

    report = []
    detailed_report = []
    column_stats = {}

    total_pass = 0
    total_fail = 0

    for table, exp_rows in expected_data.items():

        mapped_columns = mapping_df[
            mapping_df["target_table"] == table
        ]["target_column"].tolist()

        mapped_columns = list(dict.fromkeys(mapped_columns))

        table_keys = mapping_df[
            (mapping_df["target_table"] == table) &
            (mapping_df["is_key"] == "YES")
        ]["target_column"].tolist()

        table_keys = list(dict.fromkeys(table_keys))

        table_index = target_index.get(table, {})

        for exp in exp_rows:

            key = build_dynamic_key(exp, table_keys)
            tgt_rows = table_index.get(key, [])

            # ❌ Row not found → FAIL
            if not tgt_rows:
                report.append({
                    "table": table,
                    "key": key,
                    "status": "FAIL",
                    "reason": "Row not found in target"
                })
                total_fail += 1
                continue

            # ✅ STRICT: take first row ONLY (no fuzzy matching)
            #tgt = tgt_rows[0]
            tgt = None
            for candidate in tgt_rows:
                match = True
                for col in mapped_columns:
                    exp_val = normalize(exp.get(col), col)
                    tgt_val = normalize(candidate.get(col), col)
                    if exp_val != tgt_val:
                        match = False
                        break
                if match:
                    tgt = candidate
                    break
            # fallback (if no exact match found)
            if tgt is None:
                report.append({
                    "table": table,
                    "key": key,
                    "status": "FAIL",
                    "reason": "No exact matching row found"
                })
                total_fail += 1
                continue
            # ❌ Empty row detection
            if all(exp.get(col) in [None, "", "NULL"] for col in mapped_columns):
                report.append({
                    "table": table,
                    "key": key,
                    "status": "FAIL",
                    "reason": "Empty row generated in expected"
                })
                total_fail += 1
                continue

            row_match = True

            for col in mapped_columns:

                exp_val = exp.get(col, None)
                tgt_val = tgt.get(col, None)

                exp_norm = normalize(exp_val, col)
                tgt_norm = normalize(tgt_val, col)

                source_val = exp.get(f"{col}__source", None)

                # ✅ STRICT NULL HANDLING
                if exp_norm is None and tgt_norm is None:
                    status = "PASS"

                elif exp_norm is None and tgt_norm is not None:
                    status = "FAIL"
                    row_match = False

                elif exp_norm is not None and tgt_norm is None:
                    status = "FAIL"
                    row_match = False

                elif exp_norm == tgt_norm:
                    status = "PASS"

                else:
                    status = "FAIL"
                    row_match = False

                # 📊 Column stats
                if col not in column_stats:
                    column_stats[col] = {"PASS": 0, "FAIL": 0}

                column_stats[col][status] += 1

                if status == "PASS":
                    total_pass += 1
                else:
                    total_fail += 1

                # ⚠️ Transformation anomaly detection
                anomaly_flag = None
                try:
                    if source_val not in [None, "", "NULL"] and exp_val not in [None, "", "NULL"]:
                        src_num = float(source_val)
                        exp_num = float(exp_val)

                        # if value drastically changed (>10x difference)
                        if src_num != 0 and abs(exp_num / src_num) > 10:
                            anomaly_flag = "HIGH_VARIATION"
                except:
                    pass

                detailed_report.append({
                    "table": table,
                    "key": key,
                    "column": col,
                    "source_value": source_val,
                    "expected": exp_val,
                    "target": tgt_val,
                    "status": status,
                    "anomaly": anomaly_flag
                })

            # ❌ Row-level fail
            if not row_match:
                report.append({
                    "table": table,
                    "key": key,
                    "status": "FAIL",
                    "reason": "Column mismatch"
                })

    return report, detailed_report, column_stats, total_pass, total_fail