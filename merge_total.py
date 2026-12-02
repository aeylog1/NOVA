# -*- coding: utf-8 -*-
"""
merge_total.py
สคริปต์หลัก (Consolidated) สำหรับรวมไฟล์ all_assets.parquet ของแต่ละเดือน
เป็นไฟล์ all_assets_total.parquet ใน CSV_Output/all_assets/

การใช้งาน:
  python merge_total.py
  python merge_total.py --dedup
  python merge_total.py -d CSV_Output/all_assets -o CSV_Output/all_assets/all_assets_total.parquet
"""

import os
import sys
import glob
import re
import time
import shutil
import argparse
import pandas as pd
import numpy as np

# Force UTF-8 encoding on Windows console
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# กำหนด Path พื้นฐาน (รากของโปรเจกต์ NOVA)
_ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
_PARENT_CSV_DIR = os.path.join(_ROOT_DIR, "CSV_Output")
DEFAULT_SEARCH_DIR = os.path.join(_PARENT_CSV_DIR, "all_assets")
DEFAULT_OUTPUT_FILE = os.path.join(DEFAULT_SEARCH_DIR, "all_assets_total.parquet")
DEFAULT_MIRROR_OUTPUT_FILE = os.path.join(_PARENT_CSV_DIR, "all_assets_total.parquet")

# Regex เข้มงวดสำหรับโฟลเดอร์รายเดือน เช่น 2026_09, 2026-10 (ไม่จับโฟลเดอร์ backup/temp)
_MONTH_DIR_RE = re.compile(r"^\d{4}[_-]\d{2}$")

# ลำดับคอลัมน์มาตรฐาน
PREFERRED_COLUMN_ORDER = [
    "บริษัท", "บริษัทเจ้าของทรัพย์", "ID", "รหัสทรัพย์", "ชื่อโครงการ", "norm_project_name",
    "ประเภททรัพย์", "ประเภทการขาย", "ราคา",
    "ตำบล", "อำเภอ", "จังหวัด", "ภาค", "ละติจูด", "ลองจิจูด", "ชื่อประกาศ", "ลิงก์",
    "เนื้อที่ (ตร.ว.)", "พื้นที่_ตารางวา", "พื้นที่ใช้สอย (ตร.ม.)",
    "ราคาต่อตารางวา", "ราคาต่อตารางเมตร", "วันที่ดึงข้อมูล",
    "ห้องนอน", "ห้องน้ำ", "ที่จอดรถ", "ชั้น", "วันประกาศ", "เลขโฉนด",
    "โจทก์", "ศาล", "ยอดเข้าชม", "ยอดคลิก", "ราคาขายได้", "วันที่ขาย",
    "is_centroid", "_is_derived_clean", "เดือน_ข้อมูล",
]

_BAD_LOC_VALS = {
    "": np.nan, "nan": np.nan, "None": np.nan, "null": np.nan,
    "<NA>": np.nan, "NaN": np.nan, "-": np.nan,
    "ไม่มีข้อมูล": np.nan, "ไม่ระบุ": np.nan,
}

_MISSING_STR_VALS = {
    "", "nan", "None", "null", "<NA>", "NaN", "-", "ไม่มีข้อมูล", "ไม่ระบุ",
}


def _atomic_copy2(src_file, dst_file):
    """คัดลอกไฟล์แบบ Atomic เพื่อป้องกันไฟล์ Parquet เสียหายหากถูกขัดจังหวะกลางคัน"""
    dst_abs = os.path.abspath(dst_file)
    os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
    tmp_dst = f"{dst_abs}.tmp.{os.getpid()}"
    try:
        shutil.copy2(src_file, tmp_dst)
        os.replace(tmp_dst, dst_abs)
    except Exception:
        if os.path.exists(tmp_dst):
            try:
                os.remove(tmp_dst)
            except OSError:
                pass
        raise


def _parse_extract_date_iso(val):
    """Parse extraction date (ISO, US M/D/YYYY, Thai D/M/YYYY, BE years) -> (iso_str, pd.Timestamp)."""
    if val is None or pd.isna(val):
        return "", pd.NaT
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "-", "<na>", "nat"):
        return "", pd.NaT
    try:
        from modules.services.data_cleaner import _parse_announcement_date
        d_obj, _ = _parse_announcement_date(s)
        if d_obj is not None:
            return f"{d_obj.year:04d}-{d_obj.month:02d}-{d_obj.day:02d}", pd.Timestamp(year=d_obj.year, month=d_obj.month, day=d_obj.day)
    except Exception:
        pass
    m_iso = re.match(r'^(\d{4})[-/\.](\d{1,2})[-/\.](\d{1,2})', s)
    if m_iso:
        y_i, m_i, d_i = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if y_i >= 2400:
            y_i -= 543
        try:
            ts = pd.Timestamp(year=y_i, month=m_i, day=d_i)
            return ts.strftime("%Y-%m-%d"), ts
        except Exception:
            pass
    ts = pd.to_datetime(s, errors="coerce")
    if pd.notna(ts):
        return ts.strftime("%Y-%m-%d"), ts
    return s, pd.NaT


def _enforce_type_area_and_unit_rates(df, recompute_unit_rates=False):
    """Enforce condo/vacant-land area invariants and consistent unit rates across all companies."""
    if df is None or df.empty:
        return df

    if "ประเภททรัพย์" in df.columns:
        pt_s = df["ประเภททรัพย์"].astype(object).fillna("").astype(str).str.strip()
        condo_mask = pt_s.str.contains(r"ห้องชุด|คอนโด", regex=True, na=False)
        if condo_mask.any():
            if "เนื้อที่ (ตร.ว.)" in df.columns:
                df.loc[condo_mask, "เนื้อที่ (ตร.ว.)"] = ""
            if "พื้นที่_ตารางวา" in df.columns:
                df.loc[condo_mask, "พื้นที่_ตารางวา"] = np.nan
            if "ราคาต่อตารางวา" in df.columns:
                df.loc[condo_mask, "ราคาต่อตารางวา"] = np.nan

        land_mask = pt_s.isin({"ที่ดินเปล่า", "ที่ดิน", "ที่ดินว่างเปล่า", "ที่ดินเกษตรกรรม"})
        if land_mask.any():
            if "พื้นที่ใช้สอย (ตร.ม.)" in df.columns:
                df.loc[land_mask, "พื้นที่ใช้สอย (ตร.ม.)"] = np.nan
            if "ราคาต่อตารางเมตร" in df.columns:
                df.loc[land_mask, "ราคาต่อตารางเมตร"] = np.nan
            if "ชั้น" in df.columns:
                df.loc[land_mask, "ชั้น"] = ""

    if recompute_unit_rates and "ราคา" in df.columns:
        p_s = pd.to_numeric(df["ราคา"], errors="coerce").astype("float64")
        valid_p = p_s.notna() & np.isfinite(p_s) & (p_s >= 500.0)
        if "พื้นที่_ตารางวา" in df.columns:
            sqw = pd.to_numeric(df["พื้นที่_ตารางวา"], errors="coerce").astype("float64")
            puw = np.where(valid_p & sqw.notna() & (sqw > 0), p_s / sqw, np.nan).astype("float64")
            puw = np.where(np.isfinite(puw) & (puw > 0) & (puw <= 50_000_000.0), puw, np.nan)
            df["ราคาต่อตารางวา"] = puw
        if "พื้นที่ใช้สอย (ตร.ม.)" in df.columns:
            sqm = pd.to_numeric(df["พื้นที่ใช้สอย (ตร.ม.)"], errors="coerce").astype("float64")
            pum = np.where(valid_p & sqm.notna() & (sqm > 0), p_s / sqm, np.nan).astype("float64")
            pum = np.where(np.isfinite(pum) & (pum > 0) & (pum <= 20_000_000.0), pum, np.nan)
            df["ราคาต่อตารางเมตร"] = pum

    return df


def _to_clamped_nullable_int(series, min_val, max_val, dtype_name):
    """แปลง Series เป็น Nullable Int16/Int32 อย่างปลอดภัยโดย clamp/กรองค่าเกินขอบเขตเป็น NA"""
    num = pd.to_numeric(series, errors="coerce")
    # กรอง inf/-inf และค่าที่อยู่นอกช่วงก่อน cast เพื่อไม่ให้ OverflowError
    valid = num.notna() & np.isfinite(num) & (num >= min_val) & (num <= max_val)
    clean = num.where(valid, np.nan).round()
    return clean.astype(dtype_name)


def _normalize_category_cols(df):
    """จัดรูปแบบคอลัมน์หมวดหมู่ให้เป็น category สะอาดโดยคง null ในพื้นที่และไม่สร้าง 'ไม่มีข้อมูล'"""
    for c in ["บริษัท", "ประเภททรัพย์", "ประเภทการขาย"]:
        if c in df.columns:
            s_c = df[c].astype(object).where(df[c].notna(), "").astype(str).str.strip()
            if c == "ประเภททรัพย์":
                s_c = s_c.replace({
                    "": "อื่นๆ", "nan": "อื่นๆ", "None": "อื่นๆ",
                    "null": "อื่นๆ", "<NA>": "อื่นๆ", "ไม่มีข้อมูล": "อื่นๆ",
                })
            elif c == "ประเภทการขาย":
                s_c = s_c.replace({
                    "": "ขาย", "nan": "ขาย", "None": "ขาย",
                    "null": "ขาย", "<NA>": "ขาย", "ไม่มีข้อมูล": "ขาย",
                })
            elif c == "บริษัท":
                s_c = s_c.replace({
                    "": np.nan, "nan": np.nan, "None": np.nan,
                    "null": np.nan, "<NA>": np.nan, "NaN": np.nan,
                })
            df[c] = s_c.astype("category")

    for c in ["จังหวัด", "อำเภอ", "ตำบล", "ภาค"]:
        if c in df.columns:
            s_l = df[c].astype(object).where(df[c].notna(), "").astype(str).str.strip().replace(_BAD_LOC_VALS)
            df[c] = s_l.astype("category")

    return df


def sync_and_find_monthly_files(search_dir=DEFAULT_SEARCH_DIR, parent_csv_dir=None):
    """
    ค้นหาโฟลเดอร์รายเดือน (YYYY_MM หรือ YYYY-MM) ใน search_dir (CSV_Output/all_assets)
    และตรวจสอบว่าใน parent_csv_dir (CSV_Output) มีเดือนใหม่ๆ ที่ยังไม่ได้ sync เข้ามาหรือไม่
    """
    search_abs = os.path.abspath(search_dir)
    if parent_csv_dir is None:
        if search_abs == os.path.abspath(DEFAULT_SEARCH_DIR):
            parent_csv_dir = _PARENT_CSV_DIR
        elif os.path.basename(search_abs).lower() == "all_assets":
            parent_csv_dir = os.path.dirname(search_abs)
        else:
            parent_csv_dir = None

    month_folders = {}

    # 1. ตรวจสอบโฟลเดอร์รายเดือนใน search_dir (all_assets/)
    if os.path.exists(search_abs):
        for entry in os.scandir(search_abs):
            if entry.is_dir() and _MONTH_DIR_RE.match(entry.name):
                month_folders[entry.name] = entry.path

    # 2. ตรวจสอบโฟลเดอร์ใน parent_csv_dir (CSV_Output/) เผื่อมีเดือนใหม่ที่ยังไม่ได้ sync เข้ามา
    if parent_csv_dir and os.path.exists(parent_csv_dir):
        for entry in os.scandir(parent_csv_dir):
            if entry.is_dir() and entry.name.lower() not in {"all_assets", "__pycache__", "backups", "data"}:
                if _MONTH_DIR_RE.match(entry.name):
                    m_name = entry.name
                    target_local_dir = os.path.join(search_abs, m_name)
                    target_local_parquet = os.path.join(target_local_dir, "all_assets.parquet")

                    # หาไฟล์ parquet ต้นทางใน CSV_Output/<YYYY_MM>/ เพื่อเช็คว่าต้อง Sync หรืออัปเดตไฟล์ใหม่หรือไม่
                    cands = (
                        glob.glob(os.path.join(entry.path, "all_assets.parquet"))
                        + glob.glob(os.path.join(entry.path, "all_asset.parquet"))
                        + glob.glob(os.path.join(entry.path, "all_assets_monthly_*.parquet"))
                        + glob.glob(os.path.join(entry.path, "all_asset*.parquet"))
                    )
                    # ตัด duplicate path จาก glob ที่ซ้อนกัน
                    cands = list(dict.fromkeys(cands))
                    if cands:
                        cands.sort(
                            key=lambda p: (1 if os.path.basename(p).lower() == "all_assets.parquet" else 0, os.path.getmtime(p)),
                            reverse=True,
                        )
                        src_file = cands[0]
                        need_sync = not os.path.isfile(target_local_parquet)
                        if not need_sync:
                            try:
                                src_stat = os.stat(src_file)
                                dst_stat = os.stat(target_local_parquet)
                                if (src_stat.st_mtime > dst_stat.st_mtime + 1.0) or (src_stat.st_size != dst_stat.st_size):
                                    need_sync = True
                            except OSError:
                                need_sync = True

                        if need_sync:
                            print(f"  📥 กำลัง Sync ไฟล์ {m_name}: คัดลอก {os.path.basename(src_file)} -> {target_local_parquet}")
                            try:
                                _atomic_copy2(src_file, target_local_parquet)
                            except Exception as e:
                                print(f"    ⚠️ Warning copy: {e}")

                    month_folders[m_name] = target_local_dir

    # จัดเรียงตามชื่อเดือน
    sorted_months = sorted(month_folders.keys())
    matched_files = []

    for m_name in sorted_months:
        m_dir = month_folders[m_name]
        target_file = None

        cand_exact = [
            os.path.join(m_dir, "all_assets.parquet"),
            os.path.join(m_dir, "all_asset.parquet"),
            os.path.join(m_dir, "All_Assets.parquet"),
            os.path.join(m_dir, "All_Asset.parquet"),
        ]
        exact_file = None
        for c in cand_exact:
            if os.path.isfile(c):
                exact_file = c
                break

        # หากมีไฟล์ *final*.parquet ที่ใหม่กว่า all_assets.parquet ในโฟลเดอร์เดือนเดียวกัน ให้เลือกใช้ไฟล์ final
        cand_finals = [
            p for p in glob.glob(os.path.join(m_dir, "*.parquet"))
            if "final" in os.path.basename(p).lower()
            and "_backup" not in os.path.basename(p).lower()
            and "_blank" not in os.path.basename(p).lower()
            and not os.path.basename(p).startswith("all_assets_total")
        ]
        if cand_finals:
            cand_finals.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            best_final = cand_finals[0]
            if exact_file is None or os.path.getmtime(best_final) >= os.path.getmtime(exact_file):
                target_file = best_final
            else:
                target_file = exact_file
        else:
            target_file = exact_file

        if not target_file:
            cand_patterns = glob.glob(os.path.join(m_dir, "*.parquet"))
            cand_patterns = [
                p for p in cand_patterns
                if "_backup" not in os.path.basename(p).lower()
                and "_blank" not in os.path.basename(p).lower()
                and not os.path.basename(p).startswith("all_assets_total")
            ]
            if cand_patterns:
                cand_patterns.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                target_file = cand_patterns[0]

        if target_file:
            matched_files.append((m_name, target_file))
        else:
            print(f"⚠️  ไม่พบไฟล์ Parquet ในโฟลเดอร์ {m_name}")

    return matched_files


def standardize_dataframe(df, month_tag=None):
    """
    จัดชนิดข้อมูล (Data Types) ให้เป็นระเบียบและเป็นมาตรฐานเดียวกัน
    เพื่อป้องกัน Type Mismatch ระหว่าง PyArrow เมื่อทำการรวมตาราง
    """
    df = df.copy()

    # 1. ลบ whitespace ส่วนเกินในชื่อคอลัมน์
    df.columns = [str(c).strip() for c in df.columns]

    # 2. คอลัมน์ตัวเลขทศนิยม: ใช้ float64 ทั้งหมดให้สอดคล้องกับ convert_csv_to_parquet และ Dashboard
    float_cols = [
        "ราคา", "ราคาขายได้", "ละติจูด", "ลองจิจูด",
        "พื้นที่_ตารางวา", "พื้นที่ใช้สอย (ตร.ม.)",
        "ราคาต่อตารางวา", "ราคาต่อตารางเมตร",
    ]
    for c in float_cols:
        if c in df.columns:
            if pd.api.types.is_numeric_dtype(df[c]):
                df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
            else:
                cleaned = df[c].astype(object).where(df[c].notna(), "").astype(str).str.replace(",", "", regex=False).str.strip()
                df[c] = pd.to_numeric(cleaned, errors="coerce").astype("float64")

    # 3. คอลัมน์ตัวเลขจำนวนเต็มแบบรองรับ Null (Safe Clamped Int16 / Int32)
    for c in ["ห้องนอน", "ห้องน้ำ", "ที่จอดรถ"]:
        if c in df.columns:
            df[c] = _to_clamped_nullable_int(df[c], -32768, 32767, "Int16")

    for c in ["ยอดเข้าชม", "ยอดคลิก"]:
        if c in df.columns:
            df[c] = _to_clamped_nullable_int(df[c], -2147483648, 2147483647, "Int32")

    # 4. คอลัมน์บูลีน (Boolean) — ห้ามใช้ fillna(True) กับ _is_derived_clean
    if "is_centroid" in df.columns:
        df["is_centroid"] = df["is_centroid"].fillna(False).astype(bool)
    if "_is_derived_clean" in df.columns:
        df["_is_derived_clean"] = df["_is_derived_clean"].fillna(False).astype(bool)

    # 5. คอลัมน์ข้อความที่เป็นหมวดหมู่ (คง np.nan ในพื้นที่และไม่สร้าง 'ไม่มีข้อมูล')
    df = _normalize_category_cols(df)

    # 6. คอลัมน์ข้อความทั่วไป (String สะอาด ไร้ค่า 'nan', 'None')
    str_cols = [
        "บริษัทเจ้าของทรัพย์", "ID", "รหัสทรัพย์", "ชื่อโครงการ", "norm_project_name", "ชื่อประกาศ", "ลิงก์",
        "เนื้อที่ (ตร.ว.)", "วันที่ดึงข้อมูล", "ชั้น", "วันประกาศ",
        "เลขโฉนด", "ศาล", "โจทก์", "วันที่ขาย",
    ]
    for c in str_cols:
        if c in df.columns:
            df[c] = df[c].astype(object).where(df[c].notna(), "").astype(str).str.strip().replace({
                "nan": "", "None": "", "null": "", "<NA>": "", "NaN": "",
            })

    if "วันที่ดึงข้อมูล" in df.columns and not df.empty:
        u_dt = df["วันที่ดึงข้อมูล"].dropna().unique()
        iso_map = {d: _parse_extract_date_iso(d)[0] for d in u_dt}
        df["วันที่ดึงข้อมูล"] = df["วันที่ดึงข้อมูล"].map(iso_map).fillna("").astype(str)

    # 7. เพิ่มแท็กเดือนที่มาของข้อมูล
    if month_tag:
        if "เดือน_ข้อมูล" not in df.columns:
            df["เดือน_ข้อมูล"] = str(month_tag)
        else:
            s_m = df["เดือน_ข้อมูล"].astype(object).where(df["เดือน_ข้อมูล"].notna(), "").astype(str).str.strip()
            df["เดือน_ข้อมูล"] = s_m.replace({"": str(month_tag), "nan": str(month_tag), "None": str(month_tag)})

    return df


def _is_missing_for_backfill(series, col_name):
    """ตรวจสอบว่าค่าใดถือว่าว่าง/ขาดหายสำหรับการ backfill"""
    if col_name == "_is_derived_clean":
        return series.isna()
    if pd.api.types.is_bool_dtype(series) or pd.api.types.is_numeric_dtype(series):
        return series.isna()
    s_str = series.astype(object).where(series.notna(), "").astype(str).str.strip()
    return series.isna() | s_str.isin(_MISSING_STR_VALS)


def deduplicate_combined_df(
    combined_df,
    keep="first",
    backfill=True,
    chayo_link_key=True,
    return_stats=False,
):
    """
    ตัดรายการซ้ำซ้อนตาม ('บริษัท', 'ID') โดยค่าเริ่มต้นเก็บรายการที่เก่าที่สุด (keep='first')
    - ยกเว้นบริษัท Chayo555: ใช้คีย์ ('บริษัท', 'ID', 'ลิงก์') เพื่อไม่ยุบทรัพย์คนละแปลงที่ใช้ ID เดียวกัน
    - ไม่ยุบแถวที่ ID ว่างเข้าด้วยกัน (เก็บไว้ทุกแถว)
    - เรียงตาม เดือน_ข้อมูล และ datetime ของ วันที่ดึงข้อมูล
    - หาก backfill=True: คงค่าเดิมของแถวที่เก็บไว้เป็นหลัก แต่เติมเฉพาะช่องที่ว่าง/null จากแถวซ้ำของทรัพย์เดียวกัน
    """
    if keep not in ("first", "last"):
        raise ValueError(f"keep must be 'first' or 'last', got {keep!r}")

    stats = {"backfill_counts": {}}
    if combined_df.empty:
        return (combined_df, 0, stats) if return_stats else (combined_df, 0)
    if "ID" not in combined_df.columns or "บริษัท" not in combined_df.columns:
        return (combined_df, 0, stats) if return_stats else (combined_df, 0)

    before_count = len(combined_df)
    id_clean = combined_df["ID"].astype(object).where(combined_df["ID"].notna(), "").astype(str).str.strip()
    non_empty_mask = id_clean.ne("")

    df_with_id = combined_df.loc[non_empty_mask].copy()
    df_empty_id = combined_df.loc[~non_empty_mask].copy()

    if not df_with_id.empty:
        # สร้าง sort key เชิงเวลาจริงแทนการเรียงแบบ string (รองรับ ISO, M/D/YYYY, D/M/YYYY และ พ.ศ.)
        if "วันที่ดึงข้อมูล" in df_with_id.columns:
            u_dts = df_with_id["วันที่ดึงข้อมูล"].dropna().unique()
            dt_map = {d: _parse_extract_date_iso(d)[1] for d in u_dts}
            dt_sort = df_with_id["วันที่ดึงข้อมูล"].map(dt_map)
        else:
            dt_sort = pd.Series(pd.NaT, index=df_with_id.index)

        if "เดือน_ข้อมูล" in df_with_id.columns:
            month_raw = df_with_id["เดือน_ข้อมูล"].astype(object).where(df_with_id["เดือน_ข้อมูล"].notna(), "").astype(str).str.strip()
            month_sort = month_raw.str.replace("-", "_", regex=False).replace({"": np.nan, "nan": np.nan, "None": np.nan})
        else:
            month_sort = pd.Series(np.nan, index=df_with_id.index, dtype=object)

        comp_key = df_with_id["บริษัท"].astype(object).where(df_with_id["บริษัท"].notna(), "").astype(str).str.strip()
        id_key = df_with_id["ID"].astype(object).where(df_with_id["ID"].notna(), "").astype(str).str.strip()
        subkey = pd.Series("", index=df_with_id.index, dtype=object)
        if chayo_link_key and "ลิงก์" in df_with_id.columns:
            is_chayo = comp_key.str.lower().eq("chayo555")
            if is_chayo.any():
                link_clean = df_with_id.loc[is_chayo, "ลิงก์"].astype(object).where(df_with_id.loc[is_chayo, "ลิงก์"].notna(), "").astype(str).str.strip()
                subkey.loc[is_chayo] = link_clean

        df_with_id["_tmp_key_comp"] = comp_key
        df_with_id["_tmp_key_id"] = id_key
        df_with_id["_tmp_key_sub"] = subkey
        df_with_id["_tmp_sort_month"] = month_sort
        df_with_id["_tmp_sort_dt"] = dt_sort
        df_with_id["_tmp_sort_pos"] = np.arange(len(df_with_id))

        na_pos = "last" if keep == "first" else "first"
        df_with_id = df_with_id.sort_values(
            by=["_tmp_sort_month", "_tmp_sort_dt", "_tmp_sort_pos"],
            ascending=[True, True, True],
            na_position=na_pos,
            kind="mergesort",
        )

        key_cols = ["_tmp_key_comp", "_tmp_key_id", "_tmp_key_sub"]
        tmp_cols = key_cols + ["_tmp_sort_month", "_tmp_sort_dt", "_tmp_sort_pos"]

        if backfill:
            dup_group_mask = df_with_id.duplicated(subset=key_cols, keep=False)
            unique_part = df_with_id.loc[~dup_group_mask].drop(columns=tmp_cols)
            dup_part = df_with_id.loc[dup_group_mask].copy()

            if not dup_part.empty:
                dup_part["_tmp_gid"] = dup_part.groupby(key_cols, sort=False, observed=True).ngroup()
                base_df = dup_part.drop_duplicates(subset=["_tmp_gid"], keep=keep).set_index("_tmp_gid")

                # แยก (ละติจูด, ลองจิจูด, is_centroid) ออกมา Backfill แบบ Atomic Triplet และคำนวณราคาต่อหน่วยใหม่หลัง Backfill (MERGE-03)
                skip_cols = set(tmp_cols) | {
                    "_tmp_gid", "บริษัท", "ID", "เดือน_ข้อมูล", "วันที่ดึงข้อมูล",
                    "ละติจูด", "ลองจิจูด", "is_centroid",
                    "ราคาต่อตารางวา", "ราคาต่อตารางเมตร",
                }
                orig_cols = [c for c in combined_df.columns if c in base_df.columns]

                for col in orig_cols:
                    if col in skip_cols:
                        continue
                    miss_mask = _is_missing_for_backfill(base_df[col], col)
                    if not miss_mask.any():
                        continue
                    need_gids = base_df.index[miss_mask]
                    cand = dup_part.loc[dup_part["_tmp_gid"].isin(need_gids), ["_tmp_gid", col]]
                    valid_mask = ~_is_missing_for_backfill(cand[col], col)
                    cand = cand.loc[valid_mask]
                    if cand.empty:
                        continue
                    cand = cand.drop_duplicates(subset=["_tmp_gid"], keep=keep)
                    fill_series = cand.set_index("_tmp_gid")[col]

                    if isinstance(base_df[col].dtype, pd.CategoricalDtype):
                        base_df[col] = base_df[col].astype(object)
                        base_df.loc[fill_series.index, col] = fill_series.astype(object)
                    elif col == "_is_derived_clean" and pd.api.types.is_bool_dtype(base_df[col]):
                        base_df.loc[fill_series.index, col] = fill_series.astype(bool)
                    else:
                        base_df.loc[fill_series.index, col] = fill_series

                    stats["backfill_counts"][col] = int(len(fill_series))

                # Atomic coordinate triplet backfill: copy (ละติจูด, ลองจิจูด, is_centroid) from the SAME donor (prefer non-centroid donor)
                if "ละติจูด" in base_df.columns and "ลองจิจูด" in base_df.columns:
                    base_lat = pd.to_numeric(base_df["ละติจูด"], errors="coerce")
                    base_lon = pd.to_numeric(base_df["ลองจิจูด"], errors="coerce")
                    miss_geo = base_lat.isna() | base_lon.isna()
                    if miss_geo.any():
                        need_geo_gids = base_df.index[miss_geo]
                        geo_cols = ["_tmp_gid", "ละติจูด", "ลองจิจูด"] + (["is_centroid"] if "is_centroid" in dup_part.columns else [])
                        cand_g = dup_part.loc[dup_part["_tmp_gid"].isin(need_geo_gids), geo_cols].copy()
                        c_lat = pd.to_numeric(cand_g["ละติจูด"], errors="coerce")
                        c_lon = pd.to_numeric(cand_g["ลองจิจูด"], errors="coerce")
                        valid_g = c_lat.between(5.5, 20.6) & c_lon.between(97.3, 105.7)
                        cand_g = cand_g.loc[valid_g].copy()
                        if not cand_g.empty:
                            if "is_centroid" in cand_g.columns:
                                cand_g["_cen_rank"] = cand_g["is_centroid"].fillna(False).astype(bool).astype(int)
                                # Prefer real GPS (0) over centroid (1), preserving chronological order within each rank
                                if keep == "last":
                                    cand_g = cand_g.sort_values("_cen_rank", ascending=False, kind="mergesort")
                                else:
                                    cand_g = cand_g.sort_values("_cen_rank", ascending=True, kind="mergesort")
                            cand_g = cand_g.drop_duplicates(subset=["_tmp_gid"], keep=keep).set_index("_tmp_gid")
                            base_df.loc[cand_g.index, "ละติจูด"] = pd.to_numeric(cand_g["ละติจูด"], errors="coerce").astype("float64")
                            base_df.loc[cand_g.index, "ลองจิจูด"] = pd.to_numeric(cand_g["ลองจิจูด"], errors="coerce").astype("float64")
                            if "is_centroid" in base_df.columns and "is_centroid" in cand_g.columns:
                                base_df.loc[cand_g.index, "is_centroid"] = cand_g["is_centroid"].fillna(False).astype(bool)
                            stats["backfill_counts"]["ละติจูด"] = int(len(cand_g))
                            stats["backfill_counts"]["ลองจิจูด"] = int(len(cand_g))

                # Recompute unit rates cleanly from winning row's price & final area (never mix price/unit-rate across months)
                base_df = _enforce_type_area_and_unit_rates(base_df, recompute_unit_rates=True)

                base_clean = base_df.reset_index(drop=True).drop(columns=tmp_cols, errors="ignore")
                if unique_part.empty:
                    df_with_id = base_clean
                else:
                    df_with_id = pd.concat([unique_part, base_clean], ignore_index=True)
            else:
                df_with_id = unique_part
        else:
            df_with_id = df_with_id.drop_duplicates(subset=key_cols, keep=keep)
            df_with_id = df_with_id.drop(columns=tmp_cols)

    if df_empty_id.empty:
        result = df_with_id.reset_index(drop=True)
    elif df_with_id.empty:
        result = df_empty_id.reset_index(drop=True)
    else:
        result = pd.concat([df_with_id, df_empty_id], ignore_index=True)

    diff = before_count - len(result)
    return (result, diff, stats) if return_stats else (result, diff)


def merge_all_monthly_assets(search_dir=DEFAULT_SEARCH_DIR,
                             output_file=DEFAULT_OUTPUT_FILE,
                             dedup=True,
                             keep="first",
                             backfill=True,
                             chayo_link_key=True,
                             add_month_tag=True,
                             parent_csv_dir=None,
                             mirror_output_file=DEFAULT_MIRROR_OUTPUT_FILE):
    """
    ฟังก์ชันหลักในการรวมไฟล์ all_assets.parquet จากแต่ละเดือน
    """
    start_time = time.time()
    print("=" * 75)
    print("🚀 เริ่มกระบวนการรวมไฟล์ Parquet รายเดือน เป็น all_assets_total.parquet")
    print("=" * 75)
    print(f"📁 ที่ตั้งโฟลเดอร์หลัก: {os.path.abspath(search_dir)}")
    print(f"🎯 ไฟล์ผลลัพธ์:         {os.path.abspath(output_file)}")
    if mirror_output_file and os.path.abspath(mirror_output_file) != os.path.abspath(output_file):
        print(f"🪞 ไฟล์ซิงค์ปลายทาง:    {os.path.abspath(mirror_output_file)}")
    print("-" * 75)

    # 1. ค้นหาและซิงค์ไฟล์ all_assets.parquet ของแต่ละเดือน
    matched = sync_and_find_monthly_files(search_dir=search_dir, parent_csv_dir=parent_csv_dir)
    if not matched:
        print("❌ ไม่พบไฟล์ all_assets.parquet ในโฟลเดอร์รายเดือนใดๆ เลย")
        return False

    print(f"📦 พบไฟล์รายเดือนทั้งหมด {len(matched)} เดือน:")
    total_raw_rows = 0
    dfs = []

    # 2. อ่านข้อมูลและจัด DataType ทีละเดือน
    for idx, (month_name, fpath) in enumerate(matched, 1):
        try:
            f_size = os.path.getsize(fpath) / (1024 * 1024)
            df_m = pd.read_parquet(fpath)
            rows = len(df_m)
            total_raw_rows += rows
            print(f"  [{idx}/{len(matched)}] โฟลเดอร์ {month_name:<8s} : {os.path.basename(fpath):<28s} | {rows:>9,d} แถว | {f_size:>6.2f} MB")

            df_std = standardize_dataframe(df_m, month_tag=month_name if add_month_tag else None)
            # อัปเกรดสแนปช็อตเดือนเก่าที่ _is_derived_clean ยังเป็น False เพื่อเปิด Dashboard Fast-Path (MERGE-03)
            needs_derive = (
                "_is_derived_clean" not in df_std.columns
                or not bool(df_std["_is_derived_clean"].fillna(False).astype(bool).all())
            )
            if needs_derive and not df_std.empty:
                try:
                    if _ROOT_DIR not in sys.path:
                        sys.path.insert(0, _ROOT_DIR)
                    from modules.services.data_cleaner import ensure_derived_cols
                    df_std = ensure_derived_cols(df_std)
                    df_std = standardize_dataframe(df_std, month_tag=month_name if add_month_tag else None)
                    print(f"      ✨ อัปเกรดคอลัมน์ Derived (_is_derived_clean=True) ให้เดือน {month_name} สำเร็จ", flush=True)
                except Exception as e_der:
                    print(f"      ⚠️ Warning upgrade derived cols ({month_name}): {e_der}", flush=True)
            dfs.append(df_std)
        except Exception as e:
            print(f"  ❌ ไม่สามารถอ่านไฟล์ {fpath}: {e}")

    if not dfs:
        print("❌ ไม่มีข้อมูลที่สามารถรวมได้")
        return False

    # 3. Concatenate รวม DataFrame
    print("-" * 75)
    print("🔄 กำลังรวมข้อมูลเข้าด้วยกัน (Concatenating DataFrames)...", flush=True)
    combined_df = pd.concat(dfs, ignore_index=True)
    print(f"  [+] จำนวนรายการรวมก่อนตรวจสอบความซ้ำซ้อน: {len(combined_df):,d} แถว (ดิบ {total_raw_rows:,d} แถว)")

    # 4. ตัดรายการซ้ำซ้อน (หากเปิดใช้งาน)
    if dedup:
        combined_df, diff, dedup_stats = deduplicate_combined_df(
            combined_df,
            keep=keep,
            backfill=backfill,
            chayo_link_key=chayo_link_key,
            return_stats=True,
        )
        mode_desc = "เก่าสุด (first)" if keep == "first" else "ล่าสุด (last)"
        key_desc = "['บริษัท', 'ID'] (+ 'ลิงก์' สำหรับ Chayo555)" if chayo_link_key else "['บริษัท', 'ID']"
        print(f"  ✂️  ตัดข้อมูลซ้ำซ้อน ({key_desc}, เก็บรายการ{mode_desc}, backfill={backfill}): ออก {diff:,d} รายการ (คงเหลือ {len(combined_df):,d} แถว)")
        bf = dedup_stats.get("backfill_counts", {})
        if bf:
            top_bf = sorted(bf.items(), key=lambda x: x[1], reverse=True)
            print(f"  🩹 เติมข้อมูลช่องว่าง (Backfill) สำเร็จ {len(top_bf)} คอลัมน์:")
            for col_name, cnt in top_bf:
                print(f"      - {col_name}: {cnt:,d} แถว")

    # 5. จัดเรียงลำดับคอลัมน์และทำความสะอาดชนิดข้อมูลหลังรวมตาราง
    combined_df = _enforce_type_area_and_unit_rates(combined_df, recompute_unit_rates=False)
    # ตรวจสอบซ้ำพิกัด is_centroid ด้วย tolerance-based batch checker ป้องกันหมุด Centroid หลุดเป็น False หลัง Backfill
    if "ละติจูด" in combined_df.columns and "ลองจิจูด" in combined_df.columns:
        try:
            py_scraper_dir = os.path.join(_ROOT_DIR, "Py Scraper")
            if py_scraper_dir not in sys.path and os.path.isdir(py_scraper_dir):
                sys.path.insert(0, py_scraper_dir)
            from clean_location_util import is_centroid_coords_batch
            lat_arr = pd.to_numeric(combined_df["ละติจูด"], errors="coerce").to_numpy(dtype=np.float64)
            lon_arr = pd.to_numeric(combined_df["ลองจิจูด"], errors="coerce").to_numpy(dtype=np.float64)
            cen_detected = is_centroid_coords_batch(lat_arr, lon_arr)
            has_geo = np.isfinite(lat_arr) & np.isfinite(lon_arr)
            if "is_centroid" in combined_df.columns:
                prev_cen = combined_df["is_centroid"].fillna(False).astype(bool).to_numpy()
                combined_df["is_centroid"] = ((prev_cen | cen_detected) & has_geo).astype(bool)
            else:
                combined_df["is_centroid"] = (cen_detected & has_geo).astype(bool)
        except Exception:
            if "is_centroid" in combined_df.columns:
                combined_df["is_centroid"] = combined_df["is_centroid"].fillna(False).astype(bool)
    elif "is_centroid" in combined_df.columns:
        combined_df["is_centroid"] = combined_df["is_centroid"].fillna(False).astype(bool)
    if "_is_derived_clean" in combined_df.columns:
        combined_df["_is_derived_clean"] = combined_df["_is_derived_clean"].fillna(False).astype(bool)

    str_cols_post = [
        "บริษัทเจ้าของทรัพย์", "ID", "รหัสทรัพย์", "ชื่อโครงการ", "norm_project_name", "ชื่อประกาศ", "ลิงก์",
        "เนื้อที่ (ตร.ว.)", "วันที่ดึงข้อมูล", "ชั้น", "วันประกาศ",
        "เลขโฉนด", "ศาล", "โจทก์", "วันที่ขาย",
    ]
    for c in str_cols_post:
        if c in combined_df.columns:
            combined_df[c] = combined_df[c].astype(object).where(combined_df[c].notna(), "").astype(str).str.strip().replace({
                "nan": "", "None": "", "null": "", "<NA>": "", "NaN": "",
            })

    combined_df = _normalize_category_cols(combined_df)

    ordered_cols = [c for c in PREFERRED_COLUMN_ORDER if c in combined_df.columns]
    remaining_cols = [c for c in combined_df.columns if c not in ordered_cols]
    final_cols = ordered_cols + sorted(remaining_cols)
    combined_df = combined_df[final_cols]

    # 6. บันทึกไฟล์ Parquet ผลลัพธ์แบบ Atomic Write
    out_abs = os.path.abspath(output_file)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)
    tmp_out = f"{out_abs}.tmp.{os.getpid()}"
    print(f"💾 กำลังบันทึกไฟล์ Parquet (ZSTD Compression) ลงที่:\n    {out_abs} ...", flush=True)
    try:
        combined_df.to_parquet(tmp_out, compression="zstd", index=False)
        os.replace(tmp_out, out_abs)
    except Exception:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except OSError:
                pass
        raise

    if mirror_output_file and os.path.abspath(mirror_output_file) != out_abs:
        mirror_abs = os.path.abspath(mirror_output_file)
        print(f"🪞 กำลังซิงค์ไฟล์สำเนาแบบ Atomic ไปยัง:\n    {mirror_abs} ...", flush=True)
        _atomic_copy2(out_abs, mirror_abs)

    out_size = os.path.getsize(out_abs) / (1024 * 1024)
    elapsed = time.time() - start_time

    print("=" * 75)
    print("🎉 รวมไฟล์สำเร็จเรียบร้อย! (Merge Completed Successfully)")
    print("=" * 75)
    print(f"📁 ไฟล์ผลลัพธ์:         {out_abs}")
    print(f"📊 จำนวนรายการทั้งหมด:   {len(combined_df):,d} รายการ ({len(combined_df.columns)} คอลัมน์)")
    print(f"📦 ขนาดไฟล์ Parquet:    {out_size:.2f} MB")
    print(f"⏱️  เวลาที่ใช้ทั้งหมด:     {elapsed:.2f} วินาที")
    print("=" * 75)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="สคริปต์รวมไฟล์ all_assets.parquet รายเดือน เป็น all_assets_total.parquet")
    parser.add_argument("-d", "--dir", default=DEFAULT_SEARCH_DIR, help="โฟลเดอร์หลัก all_assets ที่เก็บโฟลเดอร์รายเดือน")
    parser.add_argument("-o", "--output", default=DEFAULT_OUTPUT_FILE, help="ไฟล์ผลลัพธ์ Parquet")
    parser.add_argument("--dedup", dest="dedup", action="store_true", default=True, help="ตัดข้อมูลซ้ำซ้อน (เปิดเป็นค่าเริ่มต้น)")
    parser.add_argument("--no-dedup", dest="dedup", action="store_false", help="ปิดการตัดข้อมูลซ้ำซ้อน (เก็บประวัติทุกเดือน)")
    parser.add_argument("--keep", choices=["first", "last"], default="first", help="เลือกรายการที่จะเก็บเมื่อซ้ำ: first=เก่าสุด (ค่าเริ่มต้น), last=ล่าสุด")
    parser.add_argument("--no-backfill", action="store_true", help="ไม่เติมช่องว่าง/null จากเดือนอื่นของทรัพย์เดียวกัน")
    parser.add_argument("--no-chayo-link-key", action="store_true", help="ใช้เฉพาะ (บริษัท, ID) กับ Chayo555 ด้วยโดยไม่แยกลิงก์")
    parser.add_argument("--no-mirror", action="store_true", help="ไม่ซิงค์ไฟล์สำเนาไปที่ CSV_Output/all_assets_total.parquet")
    parser.add_argument("--no-month-tag", action="store_true", help="ไม่เพิ่มคอลัมน์ เดือน_ข้อมูล")

    args = parser.parse_args()

    mirror_target = None if args.no_mirror else (
        DEFAULT_MIRROR_OUTPUT_FILE if os.path.abspath(args.output) == os.path.abspath(DEFAULT_OUTPUT_FILE) else None
    )

    success = merge_all_monthly_assets(
        search_dir=args.dir,
        output_file=args.output,
        dedup=args.dedup,
        keep=args.keep,
        backfill=not args.no_backfill,
        chayo_link_key=not args.no_chayo_link_key,
        add_month_tag=not args.no_month_tag,
        mirror_output_file=mirror_target,
    )

    if not success:
        sys.exit(1)
