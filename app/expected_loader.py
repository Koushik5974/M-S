from app.db import get_connection


def load_expected_data(expected_data, expected_db, mapping_df):

    conn = get_connection(expected_db)
    cursor = conn.cursor()

    for table, rows in expected_data.items():

        if not rows:
            continue

        # ✅ get columns ONLY from mapping
        table_mapping = mapping_df[mapping_df["target_table"] == table]

        target_columns = (
            table_mapping["target_column"]
            .dropna()
            .unique()
            .tolist()
        )

        for row in rows:

            # remove internal fields like __source
            filtered_row = {
                k: v for k, v in row.items()
                if "__" not in k
            }

            # ✅ keep only mapped columns
            insert_row = {
                col: filtered_row.get(col)
                for col in target_columns
                if col in filtered_row
            }

            # 🚨 skip empty rows safely
            if not insert_row:
                continue

            columns = list(insert_row.keys())
            placeholders = ", ".join(["%s"] * len(columns))
            col_names = ", ".join(columns)
            values = [insert_row[col] for col in columns]

            #query = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"
            query = f"""
                INSERT INTO {table} ({col_names})
                VALUES ({placeholders})
                ON DUPLICATE KEY UPDATE
                {', '.join([f"{col}=VALUES({col})" for col in columns])}
                """
            cursor.execute(query, values)
            try:
                cursor.execute(query, values)
            except Exception as e:
                print(f"❌ ERROR inserting into {table}")
                print("Row:", insert_row)
                print("Error:", str(e))
                raise

    conn.commit()
    cursor.close()
    conn.close()