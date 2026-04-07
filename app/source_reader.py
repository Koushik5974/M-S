from app.db import get_connection
from app.utils import extract_value, build_key, get_key_columns


def get_source_tables(mapping_df):
    tables = mapping_df["source_table"].dropna().unique().tolist()
    return [table for table in tables if str(table).strip()]


def fetch_source_data(source_db, mapping_df):
    conn = get_connection(source_db)
    cursor = conn.cursor(dictionary=True)

    all_data = {}
    for table in get_source_tables(mapping_df):
        cursor.execute(f"SELECT * FROM {source_db}.{table}")
        all_data[table] = cursor.fetchall()

    cursor.close()
    conn.close()

    return all_data


def _build_transaction_id(row, header_keys):
    transaction_id = extract_value(row, "TRANSACTION_ID") or extract_value(row, "transaction_id")
    if transaction_id not in [None, "", "NULL"]:
        return str(transaction_id).strip()

    if header_keys:
        return build_key(row, header_keys)

    return None


def group_by_transaction(all_data, mapping_df):
    header_keys = get_key_columns(mapping_df, "HEADER")
    grouped = {}

    is_structured_mapping = "sheet_name" in mapping_df.columns

    if not is_structured_mapping:
        table_name = list(all_data.keys())[0]
        rows = all_data[table_name]

        for row in rows:
            txn_id = _build_transaction_id(row, header_keys)
            if txn_id is None:
                continue

            grouped.setdefault(txn_id, []).append(row)

        return grouped

    for table_name, rows in all_data.items():
        for row in rows:
            txn_id = _build_transaction_id(row, header_keys)
            if txn_id is None:
                continue

            grouped.setdefault(txn_id, {})
            grouped[txn_id].setdefault(table_name, [])
            grouped[txn_id][table_name].append(row)

    return grouped
