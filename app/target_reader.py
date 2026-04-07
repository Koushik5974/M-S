from app.db import get_connection

def get_target_tables(mapping_df):
    return mapping_df["target_table"].dropna().unique().tolist()

def fetch_target_data(target_db, mapping_df):
    conn = get_connection(target_db)
    cursor = conn.cursor(dictionary=True)
    target_tables = get_target_tables(mapping_df)
    all_data = {}
    for table in target_tables:
        query = f"SELECT * FROM {target_db}.{table}"
        cursor.execute(query)
        rows = cursor.fetchall()
        all_data[table] = rows
    cursor.close()
    conn.close()
    return all_data