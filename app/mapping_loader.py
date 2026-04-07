import pandas as pd


MAPPING_SHEETS_TO_SKIP = {"Version", "SAGG Extracts"}
HEADER_LEVEL_TABLES = {"tblSaggHeader", "tblSaggOperatorActionHeader"}


def _clean_cell(value):
    if pd.isna(value):
        return None

    text = str(value).strip()
    return text or None


def _split_multiline(value):
    cleaned = _clean_cell(value)
    if not cleaned:
        return []

    parts = [part.strip() for part in cleaned.split("\n")]
    return [part for part in parts if part]


def _find_mapping_start(df):
    for idx, row in df.iterrows():
        first = _clean_cell(row.iloc[0])
        fourth = _clean_cell(row.iloc[3]) if len(row) > 3 else None

        if first in {"SAGG", "SAGGB"} and fourth == "Extract":
            return idx

    return None


def _parse_join_rows(df, mapping_start_idx):
    join_rows = []

    for row_idx in range(mapping_start_idx):
        row = df.iloc[row_idx]
        values = [_clean_cell(val) for val in row.tolist()]

        if len(values) < 4:
            continue

        left_side, right_side, join_key, join_type = values[:4]

        if not left_side or left_side == "LEFT SIDE":
            continue

        if not right_side or not join_key or not join_type:
            continue

        join_rows.append(
            {
                "join_left": left_side,
                "join_right": right_side,
                "join_key": join_key,
                "join_type": join_type,
            }
        )

    return join_rows


def _parse_mapping_rows(sheet_name, df, mapping_start_idx, join_rows):
    records = []
    current_record = None

    for row_idx in range(mapping_start_idx + 2, len(df)):
        row = df.iloc[row_idx]
        values = [_clean_cell(val) for val in row.tolist()]

        if not any(values):
            continue

        source_column = values[0]
        source_table = values[1] if len(values) > 1 else None
        source_dtype = values[2] if len(values) > 2 else None
        dataset = values[3] if len(values) > 3 else None
        extract_column = values[4] if len(values) > 4 else None
        key_flag = values[5] if len(values) > 5 else None
        transformation = values[6] if len(values) > 6 else None
        target_table = values[7] if len(values) > 7 else sheet_name
        target_column = values[8] if len(values) > 8 else None
        remarks = values[9] if len(values) > 9 else None

        if target_table and target_table.startswith("tblSagg") and not target_column:
            target_column = extract_column

        if target_table and not target_table.startswith("tblSagg") and target_column:
            target_column = extract_column
            target_table = values[7] if len(values) > 7 else sheet_name

        starts_new_mapping = any([source_column, source_table, dataset, target_column, transformation, target_table])

        if starts_new_mapping and source_column and source_table and target_column:
            current_record = {
                "sheet_name": sheet_name,
                "source_column": source_column,
                "source_table": source_table,
                "source_dtype": source_dtype,
                "dataset": dataset,
                "extract_column": extract_column,
                "target_column": target_column,
                "target_table": target_table or sheet_name,
                "key_flag": key_flag,
                "transformation_logic": transformation,
                "remarks": remarks,
                "join_instructions": join_rows,
            }
            records.append(current_record)
            continue

        if current_record is None:
            continue

        if source_table:
            current_record["source_table"] = "\n".join(
                [current_record["source_table"], source_table]
            ).strip()

        if source_column:
            current_record["source_column"] = "\n".join(
                [current_record["source_column"], source_column]
            ).strip()

        if source_dtype:
            current_record["source_dtype"] = "\n".join(
                [current_record["source_dtype"], source_dtype]
            ).strip()

        if dataset:
            current_record["dataset"] = "\n".join(
                [current_record["dataset"], dataset]
            ).strip()

        if transformation:
            existing_logic = current_record.get("transformation_logic")
            current_record["transformation_logic"] = "\n".join(
                [part for part in [existing_logic, transformation] if part]
            ).strip()

        if remarks:
            existing_remarks = current_record.get("remarks")
            current_record["remarks"] = "\n".join(
                [part for part in [existing_remarks, remarks] if part]
            ).strip()

    return records


def _derive_transformation_type(logic):
    if not logic:
        return "MOVE"

    normalized = logic.strip()
    upper_logic = normalized.upper()

    if upper_logic == "MOVE":
        return "MOVE"
    if upper_logic.startswith("ASINTEGER("):
        return "AS_INTEGER"
    if "DERIVED IN ETL" in upper_logic:
        return "DERIVED"
    if "REF DATA" in upper_logic:
        return "REF_DATA"
    if "LOOKUP" in upper_logic:
        return "LOOKUP"
    if upper_logic.startswith("IF ") or "\nIF " in upper_logic or "THEN" in upper_logic:
        return "CONDITIONAL"
    if "SUM(" in upper_logic or "AGGREGATION" in upper_logic:
        return "AGGREGATE"

    return "EXPRESSION"


def _infer_level(target_table):
    return "HEADER" if target_table in HEADER_LEVEL_TABLES else "LINE"


def _normalise_records(records):
    normalised = []

    for record in records:
        source_tables = _split_multiline(record["source_table"]) or [record["source_table"]]
        source_columns = _split_multiline(record["source_column"]) or [record["source_column"]]
        row_count = max(len(source_tables), len(source_columns))

        for idx in range(row_count):
            source_table = source_tables[idx] if idx < len(source_tables) else source_tables[-1]
            source_column = source_columns[idx] if idx < len(source_columns) else source_columns[-1]

            normalised.append(
                {
                    "sheet_name": record["sheet_name"],
                    "source_table": source_table,
                    "source_column": source_column,
                    "source_path": source_column,
                    "source_dtype": record["source_dtype"],
                    "dataset": record["dataset"],
                    "extract_column": record.get("extract_column"),
                    "target_table": record["target_table"],
                    "target_column": record["target_column"],
                    "is_key": "YES" if str(record.get("key_flag", "")).strip().upper() == "Y" else "NO",
                    "level": _infer_level(record["target_table"]),
                    "transformation_type": _derive_transformation_type(record["transformation_logic"]),
                    "transformation_logic": record["transformation_logic"],
                    "remarks": record["remarks"],
                    "join_instructions": record["join_instructions"],
                }
            )

    return normalised


def load_mapping(path):
    flat_mapping = pd.read_excel(path)
    flat_columns = {str(col).strip() for col in flat_mapping.columns}
    required_flat_columns = {
        "source_table",
        "source_path",
        "target_table",
        "target_column",
        "transformation_type",
        "transformation_logic",
        "is_key",
        "level",
    }

    if required_flat_columns.issubset(flat_columns):
        flat_mapping.columns = [str(col).strip() for col in flat_mapping.columns]
        return flat_mapping

    workbook = pd.read_excel(path, sheet_name=None, header=None)
    all_records = []

    for sheet_name, raw_df in workbook.items():
        if sheet_name in MAPPING_SHEETS_TO_SKIP:
            continue

        mapping_start_idx = _find_mapping_start(raw_df)
        if mapping_start_idx is None:
            continue

        join_rows = _parse_join_rows(raw_df, mapping_start_idx)
        records = _parse_mapping_rows(sheet_name, raw_df, mapping_start_idx, join_rows)
        all_records.extend(_normalise_records(records))

    mapping_df = pd.DataFrame(all_records)

    if mapping_df.empty:
        raise ValueError(f"No mapping rows could be parsed from workbook: {path}")

    return mapping_df
