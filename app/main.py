from fastapi import FastAPI
from app.mapping_loader import load_mapping
from app.source_reader import fetch_source_data, group_by_transaction
from app.transformer import transform_transaction
from app.target_reader import fetch_target_data
from app.validator import index_target_data, validate_data
from app.expected_loader import load_expected_data
from fastapi.responses import StreamingResponse
from app.report_generator import generate_excel_report

import os
import json

app = FastAPI()

# ================= LOAD MAPPING =================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
mapping_path = os.path.join(BASE_DIR, "mapping", "final_mapping_validator_v2.xlsx")
mapping_df = load_mapping(mapping_path)


# ================= NORMALIZER =================
def normalize_rows(rows):

    normalized = []

    for row in rows:

        json_data = row.get("json_data")

        if not json_data:
            continue

        try:
            import json
            data = json.loads(json_data)
        except:
            continue

        header = data.get("Header", {})
        line_items = data.get("LineItem", [])

        if isinstance(line_items, dict):
            line_items = [line_items]

        for line in line_items:

            combined = {}

            # 🔥 CRITICAL — preserve ALL original fields
            for k, v in row.items():
                combined[k] = v

            # add parsed JSON
            combined.update(header)
            combined.update(line)

            normalized.append(combined)

    return normalized


def prepare_transaction_rows(rows):
    if isinstance(rows, dict):
        return rows

    return normalize_rows(rows)


# ================= TRANSFORM =================
@app.get("/transform")
def transform(source_db: str):

    all_data = fetch_source_data(source_db, mapping_df)
    grouped = group_by_transaction(all_data, mapping_df)

    txn_id = list(grouped.keys())[0]

    prepared_rows = prepare_transaction_rows(grouped[txn_id])

    result = transform_transaction(prepared_rows, mapping_df)

    return {
        "transaction_id": txn_id,
        "input_rows": len(prepared_rows) if not isinstance(prepared_rows, dict) else sum(len(v) for v in prepared_rows.values()),
        "transformed_data": result
    }


# ================= VALIDATE =================
@app.get("/validate")
def validate(source_db: str, target_db: str):

    all_data = fetch_source_data(source_db, mapping_df)
    grouped = group_by_transaction(all_data, mapping_df)

    target_data = fetch_target_data(target_db, mapping_df)
    target_index = index_target_data(target_data, mapping_df)

    final_report = []
    detailed_report = []
    final_column_stats = {}

    total_pass = 0
    total_fail = 0

    for txn_id, rows in grouped.items():

        prepared_rows = prepare_transaction_rows(rows)

        expected_data = transform_transaction(prepared_rows, mapping_df)

        report, detail, column_stats, p, f = validate_data(
            expected_data, target_index, mapping_df
        )

        for r in report:
            r["transaction_id"] = txn_id

        final_report.extend(report)
        detailed_report.extend(detail)

        total_pass += p
        total_fail += f

        for col, stats in column_stats.items():
            if col not in final_column_stats:
                final_column_stats[col] = {"PASS": 0, "FAIL": 0}

            final_column_stats[col]["PASS"] += stats["PASS"]
            final_column_stats[col]["FAIL"] += stats["FAIL"]

    return {
        "total_transactions": len(grouped),
        "total_issues": len(final_report),
        "status": "PASS" if len(final_report) == 0 else "FAIL",
        "report": final_report
    }


# ================= DOWNLOAD =================
@app.get("/validate/download")
def download_validation_report(source_db: str, target_db: str):

    all_data = fetch_source_data(source_db, mapping_df)
    grouped = group_by_transaction(all_data, mapping_df)

    target_data = fetch_target_data(target_db, mapping_df)
    target_index = index_target_data(target_data, mapping_df)

    detailed_report = []
    column_stats = {}

    total_pass = 0
    total_fail = 0

    for txn_id, rows in grouped.items():

        prepared_rows = prepare_transaction_rows(rows)

        expected_data = transform_transaction(prepared_rows, mapping_df)

        _, detail, col_stats, p, f = validate_data(
            expected_data, target_index, mapping_df
        )

        detailed_report.extend(detail)
        total_pass += p
        total_fail += f

        for col, stats in col_stats.items():
            if col not in column_stats:
                column_stats[col] = {"PASS": 0, "FAIL": 0}

            column_stats[col]["PASS"] += stats["PASS"]
            column_stats[col]["FAIL"] += stats["FAIL"]

    excel_file = generate_excel_report(
        detailed_report,
        column_stats,
        total_pass,
        total_fail
    )

    return StreamingResponse(
        excel_file,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": "attachment; filename=validation_report.xlsx"
        }
    )


# ================= INGEST EXPECTED =================
@app.get("/ingest_expected")
def ingest_expected(source_db: str, expected_db: str):

    all_data = fetch_source_data(source_db, mapping_df)
    grouped = group_by_transaction(all_data, mapping_df)

    all_expected = {}

    for txn_id, rows in grouped.items():

        prepared_rows = prepare_transaction_rows(rows)

        expected_data = transform_transaction(prepared_rows, mapping_df)

        for table, data in expected_data.items():
            if table not in all_expected:
                all_expected[table] = []
            all_expected[table].extend(data)

    load_expected_data(all_expected, expected_db, mapping_df)

    return {
        "status": "SUCCESS",
        "message": "Expected data loaded successfully"
    }
