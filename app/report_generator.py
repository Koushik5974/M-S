import pandas as pd
from io import BytesIO


def generate_excel_report(detailed_report, column_stats, total_pass=None, total_fail=None):

    df = pd.DataFrame(detailed_report)

    # ================= FIX: DERIVE COUNTS FROM DETAILED REPORT =================
    if not df.empty:
        total_pass = (df["status"] == "PASS").sum()
        total_fail = (df["status"] == "FAIL").sum()
    else:
        total_pass = 0
        total_fail = 0

    total_comparisons = total_pass + total_fail

    # ================= SUMMARY =================
    summary_df = pd.DataFrame([{
        "Total Comparisons": total_comparisons,
        "Total Pass": total_pass,
        "Total Fail": total_fail,
        "Pass %": round((total_pass / total_comparisons) * 100, 2)
        if total_comparisons else 0
    }])

    # ================= COLUMN SUMMARY =================
    col_summary = []

    for col in df["column"].unique():
        col_df = df[df["column"] == col]

        col_summary.append({
            "Column": col,
            "Pass": (col_df["status"] == "PASS").sum(),
            "Fail": (col_df["status"] == "FAIL").sum()
        })

    col_summary_df = pd.DataFrame(col_summary)

    # ================= WRITE EXCEL =================
    output = BytesIO()

    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        summary_df.to_excel(writer, sheet_name="Summary", index=False)
        col_summary_df.to_excel(writer, sheet_name="Column_Summary", index=False)
        df.to_excel(writer, sheet_name="Detailed_Report", index=False)

    output.seek(0)
    return output