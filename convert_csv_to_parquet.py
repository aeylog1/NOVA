# -*- coding: utf-8 -*-
"""
convert_csv_to_parquet.py
สคริปต์ความเร็วสูงสำหรับแปลงและบีบอัดไฟล์ CSV รายเดือนเป็น Parquet (ZSTD Compression)
ออกแบบสำหรับ NOVA NPA Dashboard
"""

import os
import re
import sys
import glob
import math
import time
import threading
import argparse
import pandas as pd
import numpy as np

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# Force UTF-8 stdout for Thai characters on Windows console
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

try:
    from modules.config.constants import (
        PROPERTY_TYPE_MAPPING as _GLOBAL_PROP_MAP,
        SALE_TYPE_MAPPING as _GLOBAL_SALE_MAP,
        EXCLUDED_COMPANIES as _GLOBAL_EXCLUDED_COMPANIES
    )
except ImportError:
    _GLOBAL_PROP_MAP, _GLOBAL_SALE_MAP, _GLOBAL_EXCLUDED_COMPANIES = None, None, None

# ตารางการจัดกลุ่มและแปลงประเภททรัพย์สินให้เป็นมาตรฐานเดียวกันทุกค่าย
PROPERTY_TYPE_MAPPING = _GLOBAL_PROP_MAP if _GLOBAL_PROP_MAP else {
    # 1. หมวดบ้านเดี่ยว
    "บ้าน": "บ้านเดี่ยว",
    "บ้านครึ่งตึกครึ่งไม้": "บ้านเดี่ยว",
    "บ้านพร้อมกิจการ": "บ้านเดี่ยว",
    
    # 2. หมวดคอนโดมิเนียม / ห้องชุด
    "ห้องชุด": "ห้องชุดพักอาศัย",
    "คอนโด": "ห้องชุดพักอาศัย",
    "คอนโดมิเนียม": "ห้องชุดพักอาศัย",
    "ห้องชุด/คอนโดมิเนียม": "ห้องชุดพักอาศัย",
    "ห้องชุด/ตอนโดมิเนียม": "ห้องชุดพักอาศัย",
    "คอนโดมิเนียม/อาคารชุด": "ห้องชุดพักอาศัย",
    "คอนโด/อาคารชุด/ห้องชุด": "ห้องชุดพักอาศัย",
    
    # 3. หมวดทาวน์เฮ้าส์ / ทาวน์โฮม
    "ทาวน์โฮม": "ทาวน์เฮ้าส์",
    "ทาวน์เฮาส์": "ทาวน์เฮ้าส์",
    "ทาวน์เฮ้าส์/ทาวน์โฮม": "ทาวน์เฮ้าส์",
    "ทาวน์โฮม/ทาวน์เฮ้าส์": "ทาวน์เฮ้าส์",
    "ทาวน์เฮาส์/ทาวน์โฮม": "ทาวน์เฮ้าส์",
    "ทาวน์โฮม/ทาวน์เฮาส์": "ทาวน์เฮ้าส์",
    
    # 4. หมวดที่ดิน
    "ที่ดิน": "ที่ดินเปล่า",
    "ที่ดินเปล่า": "ที่ดินเปล่า",
    "ที่ดินเกษตรกรรม": "ที่ดินเปล่า",
    "ที่ดินว่างเปล่า": "ที่ดินเปล่า",
    "ที่ดินพร้อมสิ่งปลูกสร้าง": "ที่ดินพร้อมสิ่งปลูกสร้าง",
    "สวนเกษตร": "ที่ดินเปล่า",
    
    # 5. หมวดโรงงาน / โกดัง
    "โรงงาน": "โรงงาน/โกดัง",
    "โกดัง": "โรงงาน/โกดัง",
    "อาคารโรงงาน": "โรงงาน/โกดัง",
    "โกดัง/โรงงาน": "โรงงาน/โกดัง",
    "โกดัง / โรงงาน": "โรงงาน/โกดัง",
    "มินิแฟคตอรี่": "โรงงาน/โกดัง",
    "โรงสี": "โรงงาน/โกดัง",
    
    # 6. หมวดอพาร์ทเมนท์ / หอพัก
    "อพาร์ทเม้นท์": "อพาร์ทเมนท์",
    "อพาร์ตเมนต์": "อพาร์ทเมนท์",
    "อพาตเมนต์": "อพาร์ทเมนท์",
    "หอพัก": "อพาร์ทเมนท์",
    "หอพัก/อพาร์ทเมนท์": "อพาร์ทเมนท์",
    "อพาร์ทเม้นท์/หอพัก": "อพาร์ทเมนท์",
    "แฟลต": "อพาร์ทเมนท์",
    "อาคารพักอาศัย": "อพาร์ทเมนท์",
    
    # 7. หมวดอาคารพาณิชย์ / ตึกแถว / ร้านค้า
    "ตึกแถว": "อาคารพาณิชย์",
    "ห้องแถว": "อาคารพาณิชย์",
    "ร้านค้า": "อาคารพาณิชย์",
    "ร้านอาหาร": "อาคารพาณิชย์",
    "ตลาดสด": "อาคารพาณิชย์",
    "ศูนย์จำหน่ายสินค้า": "อาคารพาณิชย์",
    "ห้างสรรพสินค้า": "อาคารพาณิชย์",
    "โชว์รูม": "อาคารพาณิชย์",
    
    # 8. หมวดสำนักงาน
    "สำนักงาน": "อาคารสำนักงาน",
    "อาคารที่ทำการสาขา": "อาคารสำนักงาน",
    "ห้องชุดสำนักงาน": "ห้องชุดพาณิชยกรรม/สำนักงาน",
    "ห้องชุดพาณิชยกรรม": "ห้องชุดพาณิชยกรรม/สำนักงาน",
    "Office": "อาคารสำนักงาน",
    "Office Building": "อาคารสำนักงาน",

    # 8.1 หมวดโฮมออฟฟิศ (แยกอิสระจากอาคารพาณิชย์และอาคารสำนักงาน)
    "โฮมออฟฟิศ": "โฮมออฟฟิศ",
    "โฮมออฟฟิต": "โฮมออฟฟิศ",
    "Home Office": "โฮมออฟฟิศ",
    "home office": "โฮมออฟฟิศ",
    "Homeoffice": "โฮมออฟฟิศ",
    "homeoffice": "โฮมออฟฟิศ",
    
    # 9. หมวดโรงแรม / รีสอร์ท
    "Hotel Building": "โรงแรม/รีสอร์ท",
    "โรงแรม": "โรงแรม/รีสอร์ท",
    "รีสอร์ท": "โรงแรม/รีสอร์ท",
    
    # 10. หมวดสังหาริมทรัพย์ & อื่นๆ
    "เครื่องจักร": "สังหาริมทรัพย์",
    "บัตรสมาชิกสนามกอล์ฟ": "สังหาริมทรัพย์",
    "ส่วนโล่งหลังคาคลุม": "อื่นๆ",
    "ฟาร์มเลี้ยงสัตว์": "ฟาร์ม",
    "สถานีบริการน้ำมัน": "ปั๊มน้ำมัน",
    "ศูนย์บริการ/โชว์รูม/ปั้มน้ำมัน": "ปั๊มน้ำมัน",
}

# รายชื่อบริษัทที่คัดออกจากการประมวลผลหลัก
EXCLUDED_COMPANIES = _GLOBAL_EXCLUDED_COMPANIES if _GLOBAL_EXCLUDED_COMPANIES is not None else ['taladnudbaan', 'ตลาดนัด']

# ตารางการจัดกลุ่มและแปลงประเภทการขายให้เป็นมาตรฐานเดียวกัน
SALE_TYPE_MAPPING = _GLOBAL_SALE_MAP if _GLOBAL_SALE_MAP is not None else {
    # 1. ขายทอดตลาด (ปลอดจำนอง)
    "ปลอดการจำนอง": "ขายทอดตลาด (ปลอดจำนอง)",
    "ไม่มีภาระจำนอง": "ขายทอดตลาด (ปลอดจำนอง)",
    "ปลอดภาระผูกพัน": "ขายทอดตลาด (ปลอดจำนอง)",
    "ไม่มีภาระจำนำ": "ขายทอดตลาด (ปลอดจำนอง)",
    "ประมูล": "ขายทอดตลาด (ปลอดจำนอง)",
    
    # 2. ขายทอดตลาด (จำนองติดไป)
    "การจำนองติดไป": "ขายทอดตลาด (จำนองติดไป)",
    "การจำนำติดไป": "ขายทอดตลาด (จำนองติดไป)",
    
    # 3. ขายตรง NPA
    "ซื้อตรง": "ขาย",
    "ทรัพย์ธนาคาร": "ขาย",
    "ทรัพย์โปรโมชั่นราคาพิเศษ": "ขาย",
    "ทรัพย์โปรโมชันราคาพิเศษ": "ขาย",
    "โปรโมชั่น": "ขาย",
    "โปรโมชัน": "ขาย",
    "ทรัพย์ฝากขาย": "ขาย",
    "ฝากขาย": "ขาย",
    "ขายดาวน์": "ขาย",
    "ขาย/เช่า": "ขาย",
    "ไม่มีข้อมูล": "ขาย",
}

_RE_LAND_DASH = re.compile(r'^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$')
_RE_LAND_RAI = re.compile(r'(\d+(?:\.\d+)?)\s*ไร่')
_RE_LAND_NGAN = re.compile(r'(\d+(?:\.\d+)?)\s*งาน')
_RE_LAND_WAH = re.compile(r'(\d+(?:\.\d+)?)\s*(?:ตร\.?\s*ว\.?|ตารางวา|วา)')
_RE_SQM_ONLY = re.compile(r'(?:ตร\.?\s*ม\.?|ตารางเมตร|sq\.?\s*m|sqm)', re.I)
_RE_USABLE_NUM = re.compile(r'(?<!-)(?<![\d.])(\d+(?:\.\d+)?)')


def parse_land_sqwah(val):
    """แปลงข้อความขนาดที่ดิน (เช่น '2-1-50', '="2-1-50"' หรือ '2 ไร่ 1 งาน 50 ตร.ว.') เป็นตารางวา (float)"""
    if pd.isna(val) or not str(val).strip():
        return np.nan
    s = str(val).replace(',', '').strip()
    if s.startswith('="') and s.endswith('"'):
        s = s[2:-1].strip()
    elif s.startswith("='") and s.endswith("'"):
        s = s[2:-1].strip()
    elif s.startswith('='):
        s = s.lstrip('=').strip(' "\'')
    elif s.startswith("'"):
        s = s[1:].strip()
    if not s or s.lower() in ('nan', 'none', 'null', '-', '<na>'):
        return np.nan
    try:
        f = float(s)
        return f if (math.isfinite(f) and f > 0) else np.nan
    except ValueError:
        pass

    # Match pattern: R-G-W (e.g. 2-1-50)
    m_dash = _RE_LAND_DASH.match(s)
    if m_dash:
        r, g, w = float(m_dash.group(1)), float(m_dash.group(2)), float(m_dash.group(3))
        total = r * 400.0 + g * 100.0 + w
        return total if (math.isfinite(total) and total > 0) else np.nan

    # Match independent Thai land units (เช่น '2 ไร่ 1 งาน 50 วา', '2 ไร่ 50 ตร.ว.', '1 งาน')
    m_r = _RE_LAND_RAI.search(s)
    m_g = _RE_LAND_NGAN.search(s)
    m_w = _RE_LAND_WAH.search(s)
    if m_r or m_g or m_w:
        r = float(m_r.group(1)) if m_r else 0.0
        g = float(m_g.group(1)) if m_g else 0.0
        w = float(m_w.group(1)) if m_w else 0.0
        total = r * 400.0 + g * 100.0 + w
        return total if (math.isfinite(total) and total > 0) else np.nan

    # Reject pure sq.m. strings without Thai land units
    if _RE_SQM_ONLY.search(s):
        return np.nan
    return np.nan


def _parse_usable_area_val(val):
    """Parse usable area strings like '120', '1,250.5 ตร.ม.', '45 sqm' to positive finite float."""
    if val is None or pd.isna(val):
        return np.nan
    if isinstance(val, (int, float, np.number)):
        f = float(val)
        return f if (math.isfinite(f) and f > 0) else np.nan
    s = str(val).replace(',', '').strip()
    if not s or s.lower() in ('nan', 'none', 'null', '-', '<na>') or s.startswith('-'):
        return np.nan
    try:
        f = float(s)
        return f if (math.isfinite(f) and f > 0) else np.nan
    except ValueError:
        m = _RE_USABLE_NUM.search(s)
        if m:
            try:
                f = float(m.group(1))
                return f if (math.isfinite(f) and f > 0) else np.nan
            except ValueError:
                return np.nan
    return np.nan

def _parse_extract_date_to_iso_and_ts(val):
    """Parse extraction dates (ISO YYYY-MM-DD, US M/D/YYYY, Thai D/M/YYYY, 2/4-digit BE) -> (iso_str, pd.Timestamp)."""
    if val is None or pd.isna(val):
        return "", pd.NaT
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "null", "-", "<na>", "nat"):
        return "", pd.NaT
    try:
        from modules.services.data_cleaner import _parse_announcement_date
        d_obj, _ = _parse_announcement_date(s)
        if d_obj is not None:
            iso_s = f"{d_obj.year:04d}-{d_obj.month:02d}-{d_obj.day:02d}"
            return iso_s, pd.Timestamp(year=d_obj.year, month=d_obj.month, day=d_obj.day)
    except Exception:
        pass
    # Fallback regex when modules.services.data_cleaner is unavailable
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
    m_dmy = re.match(r'^(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{2}|\d{4})', s)
    if m_dmy:
        a_i, b_i = int(m_dmy.group(1)), int(m_dmy.group(2))
        y_s = m_dmy.group(3)
        y_i = int(y_s)
        if len(y_s) == 2:
            y_i = (2500 + y_i - 543) if y_i >= 40 else (2000 + y_i)
        elif y_i >= 2400:
            y_i -= 543
        for m_i, d_i in ((b_i, a_i), (a_i, b_i)):
            try:
                ts = pd.Timestamp(year=y_i, month=m_i, day=d_i)
                return ts.strftime("%Y-%m-%d"), ts
            except Exception:
                continue
    ts = pd.to_datetime(s, errors="coerce")
    if pd.notna(ts):
        return ts.strftime("%Y-%m-%d"), ts
    return s, pd.NaT


def _enforce_type_area_invariants(df):
    """Enforce universal condo & vacant-land area invariants across ALL companies (DATA-01 / MERGE-01)."""
    if df is None or df.empty or 'ประเภททรัพย์' not in df.columns:
        return df
    pt_s = df['ประเภททรัพย์'].astype(object).fillna('').astype(str).str.strip()
    condo_mask = pt_s.str.contains(r'ห้องชุด|คอนโด', regex=True, na=False)
    if condo_mask.any():
        if 'เนื้อที่ (ตร.ว.)' in df.columns:
            df.loc[condo_mask, 'เนื้อที่ (ตร.ว.)'] = ''
        if 'พื้นที่_ตารางวา' in df.columns:
            df.loc[condo_mask, 'พื้นที่_ตารางวา'] = np.nan
        if 'ราคาต่อตารางวา' in df.columns:
            df.loc[condo_mask, 'ราคาต่อตารางวา'] = np.nan

    land_mask = pt_s.isin({'ที่ดินเปล่า', 'ที่ดิน', 'ที่ดินว่างเปล่า', 'ที่ดินเกษตรกรรม'})
    if land_mask.any():
        if 'พื้นที่ใช้สอย (ตร.ม.)' in df.columns:
            df.loc[land_mask, 'พื้นที่ใช้สอย (ตร.ม.)'] = np.nan
        if 'ราคาต่อตารางเมตร' in df.columns:
            df.loc[land_mask, 'ราคาต่อตารางเมตร'] = np.nan
        if 'ชั้น' in df.columns:
            df.loc[land_mask, 'ชั้น'] = ''
    return df


def read_csv_safely(file_path):
    """อ่านไฟล์ CSV โดยลองตรวจหา Encoding อัตโนมัติ"""
    encodings = ['utf-8-sig', 'utf-8', 'cp874', 'tis-620', 'latin1']
    last_err = None
    for enc in encodings:
        try:
            df = pd.read_csv(file_path, encoding=enc, low_memory=False, dtype=str)
            return df, enc
        except UnicodeDecodeError as e:
            last_err = e
            continue
        except Exception as e:
            last_err = e
            break
    raise ValueError(f"ไม่สามารถอ่านไฟล์ {file_path} ด้วยการเข้ารหัสที่รองรับได้: {last_err}")

def optimize_and_clean_dataframe(df, exclude_unwanted=True, skip_project_clean=False):
    """
    ทำความสะอาด ปรับชนิดข้อมูล (Downcasting) และจัดกลุ่มประเภททรัพย์สินเพื่อประสิทธิภาพสูงสุด
    """
    print("  ⚙️  กำลังทำความสะอาดและแปลงชนิดข้อมูล (Data Optimization)...", flush=True)
    
    # 1. ลบช่องว่างในชื่อคอลัมน์
    df = df.copy()
    df.columns = [c.strip() for c in df.columns]
    
    # 2. กรองบริษัทที่ไม่ได้ใช้ออก (Taladnudbaan)
    if exclude_unwanted and 'บริษัท' in df.columns:
        before_len = len(df)
        df = df[~df['บริษัท'].astype(str).str.strip().str.lower().isin(EXCLUDED_COMPANIES)].copy()
        diff = before_len - len(df)
        if diff > 0:
            print(f"  ✂️  ตัดข้อมูลที่ไม่ได้ใช้ออก (Taladnudbaan): {diff:,} รายการ (คงเหลือ {len(df):,} รายการ)", flush=True)

    # 3. กรองประเภทการขาย 'ทรัพย์ NPL' และ 'ให้เช่า' ออกทั้งหมดตามคำสั่ง
    if 'ประเภทการขาย' in df.columns:
        df = df[~df['ประเภทการขาย'].astype(str).str.strip().isin(['ให้เช่า', 'เช่า'])].copy()
        if exclude_unwanted:
            before_len = len(df)
            df = df[~df['ประเภทการขาย'].astype(str).str.contains('NPL', case=False, na=False)].copy()
            diff = before_len - len(df)
            if diff > 0:
                print(f"  ✂️  ตัดข้อมูล 'ทรัพย์ NPL' ออก: {diff:,} รายการ (คงเหลือ {len(df):,} รายการ)", flush=True)

        # จัดกลุ่มประเภทการขายให้เป็นมาตรฐาน (Sale Type Normalization) และแทนค่าว่างเป็น 'ขาย'
        df['ประเภทการขาย'] = (
            df['ประเภทการขาย']
            .fillna('ขาย')
            .astype(str)
            .str.strip()
            .replace({'': 'ขาย', 'nan': 'ขาย', 'None': 'ขาย', 'null': 'ขาย', '<NA>': 'ขาย', 'ไม่มีข้อมูล': 'ขาย'})
            .replace(SALE_TYPE_MAPPING)
        )

        # กรองรายการที่เป็นประกาศเช่าอย่างเดียวออกทั้งหมด (Confirmed Decision #3)
        rent_mask = df['ประเภทการขาย'].isin(['ให้เช่า', 'เช่า'])
        if rent_mask.any():
            before_r = len(df)
            df = df[~rent_mask].copy()
            print(f"  ✂️  ตัดข้อมูล 'ประกาศเช่า' ออก: {before_r - len(df):,} รายการ (คงเหลือ {len(df):,} รายการ)", flush=True)

    # 4. จัดกลุ่มประเภททรัพย์สินให้เป็นมาตรฐาน (Property Type Normalization — Vectorized)
    if 'ประเภททรัพย์' in df.columns:
        df['ประเภททรัพย์'] = (
            df['ประเภททรัพย์']
            .fillna('')
            .astype(str)
            .str.strip()
            .replace({'nan': '', 'None': '', 'null': '', '<NA>': '', 'ไม่มีข้อมูล': ''})
            .replace(PROPERTY_TYPE_MAPPING)
        )
        # แยก 'อาคารพาณิชย์/โฮมออฟฟิศ' ออกเป็น อาคารพาณิชย์ และ โฮมออฟฟิศ (Vectorized)
        comm_ho_mask = df['ประเภททรัพย์'].astype(str).str.contains('อาคารพาณิชย์/โฮมออฟฟิศ|โฮมออฟฟิศ/อาคารพาณิชย์', na=False)
        if comm_ho_mask.any():
            t_col = df.loc[comm_ho_mask, 'ชื่อประกาศ'].fillna('').astype(str) if 'ชื่อประกาศ' in df.columns else pd.Series('', index=df.index[comm_ho_mask])
            p_col = df.loc[comm_ho_mask, 'ชื่อโครงการ'].fillna('').astype(str) if 'ชื่อโครงการ' in df.columns else pd.Series('', index=df.index[comm_ho_mask])
            comb = (t_col + ' ' + p_col).str.lower()
            is_ho = comb.str.contains(r'โฮมออฟฟิศ|โฮมออฟฟิต|home\s*office|homeoffice', regex=True, na=False)
            df.loc[comm_ho_mask, 'ประเภททรัพย์'] = np.where(is_ho, 'โฮมออฟฟิศ', 'อาคารพาณิชย์')

        # แยก 'บ้านเดี่ยว/ทาวน์' ออกตามชื่อประกาศ/โครงการ (Vectorized 7-type resolver)
        mixed_town_mask = df['ประเภททรัพย์'].astype(str).str.contains('บ้านเดี่ยว/ทาวน์', na=False)
        if mixed_town_mask.any():
            t_col = df.loc[mixed_town_mask, 'ชื่อประกาศ'].fillna('').astype(str) if 'ชื่อประกาศ' in df.columns else pd.Series('', index=df.index[mixed_town_mask])
            p_col = df.loc[mixed_town_mask, 'ชื่อโครงการ'].fillna('').astype(str) if 'ชื่อโครงการ' in df.columns else pd.Series('', index=df.index[mixed_town_mask])
            comb = (t_col + ' ' + p_col).str.lower()
            conds = [
                comb.str.contains(r'ตึกแถว|อาคารพาณิชย์|shophouse|พาณิชย์', regex=True, na=False),
                comb.str.contains(r'โฮมออฟฟิศ|โฮมออฟฟิต|home\s*office|homeoffice', regex=True, na=False),
                comb.str.contains(r'สำนักงาน|office', regex=True, na=False),
                comb.str.contains(r'โกดัง|โรงงาน|warehouse|factory', regex=True, na=False),
                comb.str.contains(r'ทาวน์โฮม|ทาวน์เฮ้าส์|ทาวน์เฮาส์|townhome|townhouse|ทาวน์', regex=True, na=False),
                comb.str.contains(r'ที่ดิน|land', regex=True, na=False),
                comb.str.contains(r'คอนโด|ห้องชุด|condo', regex=True, na=False),
            ]
            choices = ['อาคารพาณิชย์', 'โฮมออฟฟิศ', 'อาคารสำนักงาน', 'โรงงาน/โกดัง', 'ทาวน์เฮ้าส์', 'ที่ดินเปล่า', 'ห้องชุดพักอาศัย']
            df.loc[mixed_town_mask, 'ประเภททรัพย์'] = np.select(conds, choices, default='บ้านเดี่ยว')

        df['ประเภททรัพย์'] = df['ประเภททรัพย์'].replace({'': 'อื่นๆ'}).replace(PROPERTY_TYPE_MAPPING)

    # 4.5. ทำความสะอาดชื่อ จังหวัด/อำเภอ/ตำบล ก่อนการเติมพิกัด Centroid (ป้องกัน 'จ.อุตรดิต', 'กรุงเทพฯ' หาไม่เจอ)
    _INVALID_LOC_REPLACE = {'': np.nan, 'nan': np.nan, 'None': np.nan, 'null': np.nan, '<NA>': np.nan, 'NaN': np.nan, '-': np.nan, 'ไม่มีข้อมูล': np.nan, 'ไม่ระบุ': np.nan}
    for c in ['จังหวัด', 'อำเภอ', 'ตำบล']:
        if c in df.columns:
            s_loc = df[c].astype(object).where(df[c].notna(), '').astype(str).str.strip().str.strip(" ,;.-'\"/\\")
            if c == 'จังหวัด':
                s_loc = s_loc.str.replace(r'^(?:จ\.|จังหวัด)\s*', '', regex=True).str.strip()
                s_loc = s_loc.replace({
                    'กทม': 'กรุงเทพมหานคร', 'กทม.': 'กรุงเทพมหานคร', 'กรุงเทพ': 'กรุงเทพมหานคร',
                    'กรุงเทพฯ': 'กรุงเทพมหานคร', 'อยุธยา': 'พระนครศรีอยุธยา', 'อุตรดิต': 'อุตรดิตถ์',
                })
                bad_pv = s_loc.str.contains(r'\d', regex=True, na=False) | (~s_loc.str.contains(r'^[ก-๙]', regex=True, na=False))
                s_loc = s_loc.where(~bad_pv, '')
            elif c == 'อำเภอ':
                s_loc = s_loc.str.replace(r'^(?:อ\.|อำเภอ|เขต)\s*', '', regex=True).str.strip()
            elif c == 'ตำบล':
                s_loc = s_loc.str.replace(r'^(?:ต\.|ตำบล|แขวง)\s*', '', regex=True).str.strip()
            df[c] = s_loc.replace(_INVALID_LOC_REPLACE)

    # 5. แปลงราคาเป็นตัวเลข float64 (ป้องกันความคลาดเคลื่อนของทศนิยมในทรัพย์ราคาเกิน 16.7 ล้านบาท)
    if 'ราคา' in df.columns:
        df['ราคา'] = pd.to_numeric(
            df['ราคา'].astype(object).where(df['ราคา'].notna(), np.nan).astype(str).str.replace(r'(?:฿|บาท|THB|,|\s)', '', regex=True, case=False),
            errors='coerce',
        )
        df.loc[(~np.isfinite(df['ราคา'])) | (df['ราคา'] < 500), 'ราคา'] = np.nan
        df['ราคา'] = df['ราคา'].astype('float64')
    if 'ราคาขายได้' in df.columns:
        df['ราคาขายได้'] = pd.to_numeric(
            df['ราคาขายได้'].astype(object).where(df['ราคาขายได้'].notna(), np.nan).astype(str).str.replace(r'(?:฿|บาท|THB|,|\s)', '', regex=True, case=False),
            errors='coerce',
        )
        df.loc[(~np.isfinite(df['ราคาขายได้'])) | (df['ราคาขายได้'] < 500), 'ราคาขายได้'] = np.nan
        df['ราคาขายได้'] = df['ราคาขายได้'].astype('float64')

    # 5.5. พิกัดละติจูด/ลองจิจูด (ใช้ float64 เพื่อรักษาความแม่นยำทศนิยม 5-6 ตำแหน่งและป้องกันการเพี้ยนของ is_centroid)
    for coord_col in ['ละติจูด', 'ลองจิจูด']:
        if coord_col in df.columns:
            df[coord_col] = pd.to_numeric(df[coord_col].astype(str).str.replace(',', '').str.strip(), errors='coerce')
            df.loc[df[coord_col] == 0, coord_col] = np.nan
            df[coord_col] = df[coord_col].astype('float64')
        else:
            df[coord_col] = pd.Series(np.nan, index=df.index, dtype='float64')

    # กรองพิกัดที่อยู่นอกประเทศไทย (สอดคล้องกับกรอบพิกัดฝั่ง Dashboard: Lat 5.0-21.0, Lon 97.0-106.0)
    invalid_coords = ~(df['ละติจูด'].between(5.0, 21.0) & df['ลองจิจูด'].between(97.0, 106.0))
    df.loc[invalid_coords, ['ละติจูด', 'ลองจิจูด']] = np.nan

    # บันทึกสถานะว่าแถวใดมีพิกัดจากต้นทาง (พิกัดถูกต้อง)
    has_orig_coords = df['ละติจูด'].notna() & df['ลองจิจูด'].notna()

    # คำนวณพิกัดกึ่งกลาง (Centroid Imputation) จากฐานข้อมูล GIS ให้แถวที่ไม่มีพิกัดจริง (ยกเว้น LED Legal / LED_SOLD)
    is_centroid_batch_fn = None
    try:
        base_dir = _SCRIPT_DIR
        monthly_dir = os.path.join(base_dir, "Py Scraper") if os.path.exists(os.path.join(base_dir, "Py Scraper")) else os.path.join(base_dir, "Monthly all new")
        if monthly_dir not in sys.path:
            sys.path.insert(0, monthly_dir)
        from clean_location_util import forward_geocode_location, init_gis, is_centroid_coords_batch
        is_centroid_batch_fn = is_centroid_coords_batch
        init_gis()

        is_led_sold_mask = (df['บริษัท'].astype(str).str.strip().str.upper().isin(['LED LEGAL', 'LED_LEGAL', 'LED_SOLD'])) if 'บริษัท' in df.columns else pd.Series(False, index=df.index)
        has_loc_col = (
            (df['จังหวัด'].notna() if 'จังหวัด' in df.columns else pd.Series(False, index=df.index))
            | (df['อำเภอ'].notna() if 'อำเภอ' in df.columns else pd.Series(False, index=df.index))
        )
        need_centroid = (~has_orig_coords) & (~is_led_sold_mask) & has_loc_col
        if need_centroid.any():
            t_col_s = df.loc[need_centroid, 'ตำบล'].fillna('').astype(str).str.strip() if 'ตำบล' in df.columns else pd.Series('', index=df.index[need_centroid])
            a_col_s = df.loc[need_centroid, 'อำเภอ'].fillna('').astype(str).str.strip() if 'อำเภอ' in df.columns else pd.Series('', index=df.index[need_centroid])
            p_col_s = df.loc[need_centroid, 'จังหวัด'].fillna('').astype(str).str.strip() if 'จังหวัด' in df.columns else pd.Series('', index=df.index[need_centroid])
            unique_keys = set(zip(t_col_s, a_col_s, p_col_s))
            centroid_map = {}
            for t, a, p in unique_keys:
                c_lat, c_lng = forward_geocode_location(t, a, p)
                if c_lat and c_lng:
                    centroid_map[(t, a, p)] = (float(c_lat), float(c_lng))

            if centroid_map:
                coords = [centroid_map.get(k) for k in zip(t_col_s, a_col_s, p_col_s)]
                df.loc[need_centroid, 'ละติจูด'] = [c[0] if c else np.nan for c in coords]
                df.loc[need_centroid, 'ลองจิจูด'] = [c[1] if c else np.nan for c in coords]
                print(f"  📍 คำนวณพิกัดกึ่งกลาง (Centroid) สำเร็จ: {sum(1 for c in coords if c):,} รายการ", flush=True)

        # สำหรับ LED Legal (LED_SOLD) ห้ามใช้พิกัดกึ่งกลางตำบล/อำเภอเด็ดขาด (ใช้ tolerance-based centroid check)
        if is_led_sold_mask.any():
            sold_with_coords = is_led_sold_mask & df['ละติจูด'].notna() & df['ลองจิจูด'].notna()
            if sold_with_coords.any():
                cen_arr = is_centroid_coords_batch(
                    df.loc[sold_with_coords, 'ละติจูด'].to_numpy(),
                    df.loc[sold_with_coords, 'ลองจิจูด'].to_numpy(),
                )
                if cen_arr.any():
                    bad_sold_idx = df.index[sold_with_coords][cen_arr]
                    df.loc[bad_sold_idx, ['ละติจูด', 'ลองจิจูด']] = np.nan
    except Exception as e:
        print(f"  ⚠️ Warning Centroid Imputation: {e}", flush=True)

    # สร้างคอลัมน์ is_centroid (True = จุดกึ่งกลางตำบล/อำเภอ, False = แปลงจริง) ด้วย tolerance 5e-5 (แก้ปัญหา 1,575 แถวหลุดรอบทศนิยม)
    has_final_coords = df['ละติจูด'].notna() & df['ลองจิจูด'].notna()
    if is_centroid_batch_fn is not None:
        is_cen_known = pd.Series(
            is_centroid_batch_fn(df['ละติจูด'].to_numpy(), df['ลองจิจูด'].to_numpy()),
            index=df.index,
            dtype=bool,
        )
    else:
        lat_5 = df['ละติจูด'].round(5)
        lon_5 = df['ลองจิจูด'].round(5)
        coord_key = lat_5.astype(str) + ',' + lon_5.astype(str)
        try:
            from clean_location_util import get_known_centroids_set
            known_centroids_set = get_known_centroids_set()
        except Exception:
            try:
                from modules.services.text_clean_helpers import get_known_centroids_set
                known_centroids_set = get_known_centroids_set()
            except Exception:
                known_centroids_set = set()
        is_cen_known = coord_key.isin(known_centroids_set).fillna(False)

    df['is_centroid'] = (((~has_orig_coords) | is_cen_known) & has_final_coords).astype('bool')

    # 6. พื้นที่ใช้สอย (ตร.ม.) — รองรับข้อความมีหน่วยเช่น '120 ตร.ม.'
    area_col = None
    for c in ['พื้นที่ใช้สอย (ตร.ม.)', 'พื้นที่ใช้สอย', 'usable_area']:
        if c in df.columns:
            area_col = c
            break
    if area_col:
        raw_sqm = df[area_col]
        s_sqm = pd.to_numeric(raw_sqm.astype(str).str.replace(',', '').str.strip(), errors='coerce')
        na_sqm = s_sqm.isna() & raw_sqm.notna()
        if na_sqm.any():
            u_sqm = raw_sqm.loc[na_sqm].unique()
            s_sqm.loc[na_sqm] = raw_sqm.loc[na_sqm].map({v: _parse_usable_area_val(v) for v in u_sqm})
        s_sqm = s_sqm.where(np.isfinite(s_sqm) & (s_sqm > 0), np.nan)
        df['พื้นที่ใช้สอย (ตร.ม.)'] = s_sqm
        # แก้ไขกรณีราคาหลุดเข้าไปในช่องพื้นที่ใช้สอย
        if 'ราคา' in df.columns:
            corrupt_mask = (df['ราคา'] > 10000) & (df['พื้นที่ใช้สอย (ตร.ม.)'] == df['ราคา'])
            if 'ประเภททรัพย์' in df.columns:
                corrupt_mask |= (df['ประเภททรัพย์'].isin(['คอนโด', 'คอนโดมิเนียม', 'ห้องชุด', 'ห้องชุดพักอาศัย', 'ทาวน์เฮ้าส์', 'ทาวน์โฮม']) & (df['พื้นที่ใช้สอย (ตร.ม.)'] > 5000))
            df.loc[corrupt_mask, 'พื้นที่ใช้สอย (ตร.ม.)'] = np.nan
        df['พื้นที่ใช้สอย (ตร.ม.)'] = df['พื้นที่ใช้สอย (ตร.ม.)'].astype('float64')
    else:
        df['พื้นที่ใช้สอย (ตร.ม.)'] = pd.Series(np.nan, index=df.index, dtype='float64')

    # 7. เนื้อที่ดิน (ตารางวา) — รองรับทั้งคอลัมน์รวมและคอลัมน์แยก ไร่/งาน/ตร.ว.
    try:
        from modules.services.data_cleaner import combine_split_land_area_columns
        df, _split_land_meta = combine_split_land_area_columns(df, drop_source_cols=True)
        if _split_land_meta.get("detected"):
            _src_lbl = " + ".join(str(c) for c in _split_land_meta.get("source_cols", []))
            print(
                f"  📐 รวมคอลัมน์แยกเนื้อที่ดิน ({_src_lbl}) เป็น 'เนื้อที่ (ตร.ว.)' และ 'พื้นที่_ตารางวา' สำเร็จ: "
                f"{_split_land_meta.get('filled_rows', 0):,} รายการ",
                flush=True,
            )
    except Exception:
        pass

    if 'พื้นที่_ตารางวา' not in df.columns:
        land_str_col = None
        for c in ['พื้นที่ (ไร่-งาน-วา)', 'เนื้อที่ (ไร่-งาน-ตร.ว.)', 'เนื้อที่ (ตร.ว.)', 'เนื้อที่', 'พื้นที่ดิน']:
            if c in df.columns:
                land_str_col = c
                break
        if land_str_col:
            u_land = df[land_str_col].dropna().unique()
            land_lut = {v: parse_land_sqwah(v) for v in u_land}
            df['พื้นที่_ตารางวา'] = df[land_str_col].map(land_lut).astype('float64')
        else:
            df['พื้นที่_ตารางวา'] = pd.Series(np.nan, index=df.index, dtype='float64')
    else:
        s_sqw = pd.to_numeric(df['พื้นที่_ตารางวา'], errors='coerce')
        na_sqw = s_sqw.isna() & df['พื้นที่_ตารางวา'].notna()
        if na_sqw.any():
            u_land = df.loc[na_sqw, 'พื้นที่_ตารางวา'].unique()
            s_sqw.loc[na_sqw] = df.loc[na_sqw, 'พื้นที่_ตารางวา'].map({v: parse_land_sqwah(v) for v in u_land})
        df['พื้นที่_ตารางวา'] = s_sqw.where(np.isfinite(s_sqw) & (s_sqw > 0), np.nan).astype('float64')

    # 7.5. บังคับกฎเนื้อที่คอนโด/ที่ดินเปล่าทุกบริษัทก่อนคำนวณราคาต่อหน่วย (DATA-01 / MERGE-01)
    df = _enforce_type_area_invariants(df)

    # 8. จำนวนห้อง (ห้องนอน, ห้องน้ำ, ที่จอดรถ) และ ชั้น — clamp & round เพื่อป้องกัน decimal/overflow crash
    for c in ['ห้องนอน', 'ห้องน้ำ', 'ที่จอดรถ']:
        if c in df.columns:
            num_r = pd.to_numeric(df[c], errors='coerce')
            num_r = num_r.where(np.isfinite(num_r) & (num_r >= 0) & (num_r <= 32_767), np.nan)
            df[c] = num_r.round(0).astype('Int16')

    if 'ชั้น' in df.columns:
        df['ชั้น'] = df['ชั้น'].fillna('').astype(str).replace({'nan': '', 'None': '', 'null': '', '<NA>': '', 'NaN': '', '-': ''}).str.strip()
    else:
        df['ชั้น'] = ''

    if 'เลขโฉนด' in df.columns:
        df['เลขโฉนด'] = df['เลขโฉนด'].fillna('').astype(str).replace({'nan': '', 'None': '', 'null': '', '<NA>': '', 'NaN': '', '-': ''}).str.strip()
    else:
        df['เลขโฉนด'] = ''

    if 'โจทก์' in df.columns:
        s_pl = df['โจทก์'].fillna('').astype(str).replace({'nan': '', 'None': '', 'null': '', '<NA>': '', 'NaN': '', '-': ''}).str.strip()
        try:
            from clean_location_util import clean_plaintiff_name
        except ImportError:
            try:
                from modules.services.text_clean_helpers import clean_plaintiff_name
            except ImportError:
                clean_plaintiff_name = None
        if clean_plaintiff_name is not None:
            non_empty_pl = s_pl != ''
            if non_empty_pl.any():
                u_pl = s_pl.loc[non_empty_pl].unique()
                pl_lut = {v: clean_plaintiff_name(v) for v in u_pl}
                s_pl.loc[non_empty_pl] = s_pl.loc[non_empty_pl].map(pl_lut).fillna('')
        df['โจทก์'] = s_pl
    else:
        df['โจทก์'] = ''

    # 8.5. ยอดเข้าชม และ ยอดคลิก — ใช้ Int64 ตรงกับ ensure_derived_cols (ลดการแปลง Int32->Int64 ซ้ำซ้อน)
    for c in ['ยอดเข้าชม', 'ยอดคลิก']:
        if c in df.columns:
            num_v = pd.to_numeric(df[c], errors='coerce')
            num_v = num_v.where(np.isfinite(num_v) & (num_v >= 0) & (num_v <= 2_147_483_647), np.nan)
            df[c] = num_v.round(0).astype('Int64')
        else:
            df[c] = pd.Series(pd.NA, index=df.index, dtype='Int64')

    # 9. คำนวณราคาต่อหน่วย (ราคา/ตร.ว. และ ราคา/ตร.ม.) ด้วย float64
    valid_p = df['ราคา'].notna() & (df['ราคา'] >= 500) if 'ราคา' in df.columns else pd.Series(False, index=df.index)
    if 'ราคาต่อตารางวา' not in df.columns:
        df['ราคาต่อตารางวา'] = np.where((df['พื้นที่_ตารางวา'] > 0) & valid_p, df['ราคา'] / df['พื้นที่_ตารางวา'], np.nan).astype('float64')
    else:
        df['ราคาต่อตารางวา'] = pd.to_numeric(df['ราคาต่อตารางวา'], errors='coerce').astype('float64')
        missing_puw = df['ราคาต่อตารางวา'].isna() & (df['พื้นที่_ตารางวา'] > 0) & valid_p
        if missing_puw.any():
            df.loc[missing_puw, 'ราคาต่อตารางวา'] = df.loc[missing_puw, 'ราคา'] / df.loc[missing_puw, 'พื้นที่_ตารางวา']
        df.loc[~valid_p, 'ราคาต่อตารางวา'] = np.nan

    if 'ราคาต่อตารางเมตร' not in df.columns:
        df['ราคาต่อตารางเมตร'] = np.where((df['พื้นที่ใช้สอย (ตร.ม.)'] > 0) & valid_p, df['ราคา'] / df['พื้นที่ใช้สอย (ตร.ม.)'], np.nan).astype('float64')
    else:
        df['ราคาต่อตารางเมตร'] = pd.to_numeric(df['ราคาต่อตารางเมตร'], errors='coerce').astype('float64')
        missing_pum = df['ราคาต่อตารางเมตร'].isna() & (df['พื้นที่ใช้สอย (ตร.ม.)'] > 0) & valid_p
        if missing_pum.any():
            df.loc[missing_pum, 'ราคาต่อตารางเมตร'] = df.loc[missing_pum, 'ราคา'] / df.loc[missing_pum, 'พื้นที่ใช้สอย (ตร.ม.)']
        df.loc[~valid_p, 'ราคาต่อตารางเมตร'] = np.nan

    # ตัดราคาต่อหน่วยที่ผิดปกติเกินจริง
    df.loc[(~np.isfinite(df['ราคาต่อตารางวา'])) | (df['ราคาต่อตารางวา'] <= 0) | (df['ราคาต่อตารางวา'] > 50_000_000), 'ราคาต่อตารางวา'] = np.nan
    df.loc[(~np.isfinite(df['ราคาต่อตารางเมตร'])) | (df['ราคาต่อตารางเมตร'] <= 0) | (df['ราคาต่อตารางเมตร'] > 20_000_000), 'ราคาต่อตารางเมตร'] = np.nan

    # 10. แปลงคอลัมน์ข้อความที่มีค่าซ้ำกันเป็น Category เพื่อประหยัด RAM 80%
    if 'บริษัท' in df.columns:
        df['บริษัท'] = df['บริษัท'].fillna('ไม่มีข้อมูล').astype(str).str.strip().astype('category')
    if 'ประเภททรัพย์' in df.columns:
        df['ประเภททรัพย์'] = (
            df['ประเภททรัพย์']
            .fillna('อื่นๆ')
            .astype(str)
            .str.strip()
            .replace({'': 'อื่นๆ', 'nan': 'อื่นๆ', 'None': 'อื่นๆ', 'null': 'อื่นๆ', '<NA>': 'อื่นๆ', 'ไม่มีข้อมูล': 'อื่นๆ'})
            .astype('category')
        )
    if 'ประเภทการขาย' in df.columns:
        df['ประเภทการขาย'] = (
            df['ประเภทการขาย']
            .fillna('ขาย')
            .astype(str)
            .str.strip()
            .replace({'': 'ขาย', 'nan': 'ขาย', 'None': 'ขาย', 'null': 'ขาย', '<NA>': 'ขาย', 'ไม่มีข้อมูล': 'ขาย'})
            .astype('category')
        )

    for c in ['จังหวัด', 'อำเภอ', 'ตำบล']:
        if c in df.columns:
            df[c] = df[c].astype('category')

    # 10.5. จัดมาตรฐานชื่อโครงการ (Project Name Normalization & Recovery)
    if 'ชื่อโครงการ' in df.columns:
        try:
            if not skip_project_clean:
                base_dir = _SCRIPT_DIR
                monthly_dir = os.path.join(base_dir, "Py Scraper") if os.path.exists(os.path.join(base_dir, "Py Scraper")) else os.path.join(base_dir, "Monthly all new")
                if monthly_dir not in sys.path:
                    sys.path.insert(0, monthly_dir)
                from clean_project_util import clean_project_name, extract_project_from_title

                has_geo = all(c in df.columns for c in ['ตำบล', 'อำเภอ', 'จังหวัด'])
                clean_cache = {}
                title_cache = {}
                cleaned_projs = []

                projs = df['ชื่อโครงการ'].fillna('').astype(str).tolist()
                titles = df['ชื่อประกาศ'].fillna('').astype(str).tolist() if 'ชื่อประกาศ' in df.columns else [''] * len(df)
                tbs = df['ตำบล'].astype(object).where(df['ตำบล'].notna(), '').astype(str).replace({'ไม่มีข้อมูล': ''}).tolist() if 'ตำบล' in df.columns else [''] * len(df)
                aps = df['อำเภอ'].astype(object).where(df['อำเภอ'].notna(), '').astype(str).replace({'ไม่มีข้อมูล': ''}).tolist() if 'อำเภอ' in df.columns else [''] * len(df)
                pvs = df['จังหวัด'].astype(object).where(df['จังหวัด'].notna(), '').astype(str).replace({'ไม่มีข้อมูล': ''}).tolist() if 'จังหวัด' in df.columns else [''] * len(df)
                cps = df['บริษัท'].astype(object).where(df['บริษัท'].notna(), '').astype(str).replace({'ไม่มีข้อมูล': ''}).tolist() if 'บริษัท' in df.columns else [''] * len(df)

                for orig_p, title_p, tb, ap, pv, cp in zip(projs, titles, tbs, aps, pvs, cps):
                    orig_p_s = orig_p.strip()
                    if orig_p_s:
                        ckey = (orig_p_s, tb, ap, pv, cp)
                        if ckey in clean_cache:
                            cln = clean_cache[ckey]
                        else:
                            cln = clean_project_name(orig_p_s, tambon=tb, amphoe=ap, province=pv, company=cp) if has_geo else clean_project_name(orig_p_s, company=cp)
                            clean_cache[ckey] = cln
                    else:
                        cln = ''

                    if not cln and title_p and extract_project_from_title is not None:
                        tkey = (title_p, tb, ap, pv, cp)
                        if tkey in title_cache:
                            cln = title_cache[tkey]
                        else:
                            cln = extract_project_from_title(title_p, tambon=tb, amphoe=ap, province=pv, company=cp)
                            title_cache[tkey] = cln
                    cleaned_projs.append(cln or '')
                df['ชื่อโครงการ'] = cleaned_projs
            else:
                df['ชื่อโครงการ'] = df['ชื่อโครงการ'].fillna('').astype(str).str.strip()

            # Pre-clean norm_project_name for ultra-fast competitor matching in Dashboard
            from modules.services.data_cleaner import normalize_project_name
            u_cleaned = df['ชื่อโครงการ'].dropna().unique()
            norm_map = {p: normalize_project_name(p) for p in u_cleaned if p}
            df['norm_project_name'] = df['ชื่อโครงการ'].map(norm_map).fillna('')
            df.attrs['_project_already_cleaned'] = True
        except Exception as e:
            print(f"Warning during project normalization: {e}", flush=True)

    # 11. ตรวจสอบชื่อประกาศและลิงก์
    if 'ชื่อประกาศ' not in df.columns and 'ชื่อโครงการ' in df.columns:
        df['ชื่อประกาศ'] = df['ชื่อโครงการ']
    if 'ชื่อประกาศ' in df.columns:
        df['ชื่อประกาศ'] = df['ชื่อประกาศ'].fillna('ไม่มีชื่อ').astype(str).str.strip()

    if 'ลิงก์' in df.columns:
        df['ลิงก์'] = df['ลิงก์'].fillna('').astype(str).str.strip()

    # คัดกรองรายการที่เป็นเงินวางหลักประกันออกจาก LED Legal (ราคาขายได้ < 50% ของราคาประเมิน เฉพาะปลอดจำนอง/ไม่ระบุ — ยกเว้น 'จำนองติดไป')
    if 'บริษัท' in df.columns and 'ราคาขายได้' in df.columns and 'ราคา' in df.columns:
        is_legal = df['บริษัท'].astype(str).str.strip().str.upper().isin(['LED LEGAL', 'LED_LEGAL', 'LED_SOLD'])
        if is_legal.any():
            p_appr = pd.to_numeric(df.loc[is_legal, 'ราคา'], errors='coerce')
            p_sold = pd.to_numeric(df.loc[is_legal, 'ราคาขายได้'], errors='coerce')
            sale_l = df.loc[is_legal, 'ประเภทการขาย'].astype(object).fillna('').astype(str) if 'ประเภทการขาย' in df.columns else pd.Series('', index=df.loc[is_legal].index)
            is_mort = sale_l.str.contains(r'จำนองติดไป|จำนำติดไป', regex=True, na=False)
            is_dep = (~is_mort) & (p_appr > 0) & (p_sold > 0) & ((p_sold / p_appr) < 0.50)
            if is_dep.any():
                bad_indices = df.loc[is_legal].index[is_dep]
                print(f"  🛡️  คัดกรองรายการเงินวางหลักประกันออกจาก LED Legal: {len(bad_indices):,} รายการ (< 50% ของราคาประเมิน, ยกเว้นจำนองติดไป)", flush=True)
                df = df.drop(index=bad_indices)

    # 11.5. จัดมาตรฐาน 'วันที่ดึงข้อมูล' เป็น ISO YYYY-MM-DD (แก้ DATA-02 / MERGE-04 ก่อนเรียงลำดับ Deduplication)
    sort_ts_global = None
    if 'วันที่ดึงข้อมูล' in df.columns and not df.empty:
        u_dates = df['วันที่ดึงข้อมูล'].dropna().unique()
        iso_lut = {}
        ts_lut = {}
        for d in u_dates:
            iso_s, ts_v = _parse_extract_date_to_iso_and_ts(d)
            iso_lut[d] = iso_s
            ts_lut[d] = ts_v
        sort_ts_global = df['วันที่ดึงข้อมูล'].map(ts_lut)
        df['วันที่ดึงข้อมูล'] = df['วันที่ดึงข้อมูล'].map(iso_lut).fillna('').astype(str)

    # 12. ลบรายการซ้ำซ้อน (Deduplication)
    # ใช้ ('บริษัท', 'ID') เป็นคีย์หลักสำหรับทุกค่าย (แก้ปัญหา Baania/Chayo555/LED ที่ 'รหัสทรัพย์' ซ้ำกันข้ามแปลง/ยูนิต)
    # และใช้ ('บริษัท', 'รหัสทรัพย์') เฉพาะแถวที่ ID ว่างเปล่า โดยเรียงตาม 'วันที่ดึงข้อมูล' เพื่อคงรายการล่าสุดไว้เสมอ
    initial_cnt = len(df)
    if 'บริษัท' in df.columns and not df.empty:
        if sort_ts_global is not None and sort_ts_global.notna().any():
            df = df.assign(_sort_ts=sort_ts_global).sort_values('_sort_ts', kind='mergesort', na_position='first').drop(columns=['_sort_ts']).reset_index(drop=True)

        _empty_tokens = {'', 'nan', 'none', 'null', '-', '<na>'}
        comp_key = df['บริษัท'].astype(str).str.strip()
        id_s = df['ID'].fillna('').astype(str).str.strip() if 'ID' in df.columns else pd.Series('', index=df.index)
        code_s = df['รหัสทรัพย์'].fillna('').astype(str).str.strip() if 'รหัสทรัพย์' in df.columns else pd.Series('', index=df.index)

        has_id = ~id_s.str.lower().isin(_empty_tokens)
        has_code = (~has_id) & (~code_s.str.lower().isin(_empty_tokens))

        parts = []
        if has_id.any():
            sub_id = df.loc[has_id].copy()
            sub_id['_dedup_c'] = comp_key.loc[has_id].values
            sub_id['_dedup_k'] = id_s.loc[has_id].values
            sub_id = sub_id.drop_duplicates(subset=['_dedup_c', '_dedup_k'], keep='last').drop(columns=['_dedup_c', '_dedup_k'])
            parts.append(sub_id)
        if has_code.any():
            sub_code = df.loc[has_code].copy()
            sub_code['_dedup_c'] = comp_key.loc[has_code].values
            sub_code['_dedup_k'] = code_s.loc[has_code].values
            sub_code = sub_code.drop_duplicates(subset=['_dedup_c', '_dedup_k'], keep='last').drop(columns=['_dedup_c', '_dedup_k'])
            parts.append(sub_code)
        rem_mask = (~has_id) & (~has_code)
        if rem_mask.any():
            parts.append(df.loc[rem_mask])
        if parts:
            df = pd.concat(parts, ignore_index=True)
            df.attrs['_project_already_cleaned'] = True

    dup_removed = initial_cnt - len(df)
    if dup_removed > 0:
        print(f"  🧹  ลบรายการซ้ำซ้อน (Duplicates): {dup_removed:,} รายการ", flush=True)

    # 13. สร้างคอลัมน์ Derived (ภาค, ลิงก์ LED Bridge, ชื่อโครงการมาตรฐาน) และเปิดใช้ Fast-Path (_is_derived_clean)
    try:
        from modules.services.data_cleaner import ensure_derived_cols
        df = ensure_derived_cols(df)
        df = _enforce_type_area_invariants(df)
        # Re-enforce outlier & NaN-price unit-rate caps after ensure_derived_cols (including LED Legal sold prices)
        if 'ราคา' in df.columns:
            bad_p = df['ราคา'].isna() | (df['ราคา'] < 500)
            if 'ราคาต่อตารางวา' in df.columns:
                df.loc[bad_p | (df['ราคาต่อตารางวา'] <= 0) | (df['ราคาต่อตารางวา'] > 50_000_000), 'ราคาต่อตารางวา'] = np.nan
            if 'ราคาต่อตารางเมตร' in df.columns:
                df.loc[bad_p | (df['ราคาต่อตารางเมตร'] <= 0) | (df['ราคาต่อตารางเมตร'] > 20_000_000), 'ราคาต่อตารางเมตร'] = np.nan
    except Exception as e:
        print(f"  ⚠️ Warning ensure_derived_cols: {e}", flush=True)
        df['_is_derived_clean'] = False

    return df

def find_best_input_csv(input_path=None):
    """ค้นหาไฟล์ CSV รวมรายเดือนที่ดีที่สุดอัตโนมัติ"""
    if input_path and os.path.isfile(input_path):
        return input_path

    # Search candidates in prioritized locations (anchored to script dir + cwd)
    search_paths = []
    if input_path:
        search_paths.append(input_path)
    for base in (_SCRIPT_DIR, os.getcwd()):
        for rel in ("CSV_Output", os.path.join("Py Scraper", "CSV_Output"), os.path.join("Monthly all new", "CSV_Output"), "."):
            p = os.path.normpath(os.path.join(base, rel))
            if p not in search_paths:
                search_paths.append(p)

    candidates = []
    for sp in search_paths:
        if not os.path.exists(sp):
            continue
        if os.path.isfile(sp):
            candidates.append(sp)
            continue
            
        # Look for all_assets_monthly_*.csv recursively
        pattern1 = os.path.join(sp, "**", "all_assets_monthly_*.csv")
        pattern2 = os.path.join(sp, "all_assets_monthly_*.csv")
        pattern3 = os.path.join(sp, "**", "all_assets*.csv")
        
        found = glob.glob(pattern1, recursive=True) + glob.glob(pattern2) + glob.glob(pattern3, recursive=True)
        for f in found:
            f_norm = os.path.normpath(f)
            # อ่านเฉพาะไฟล์ปกติ ไม่ใช้ไฟล์ _BACKUP และไม่ใช้ไฟล์ no_centroid
            if "_BACKUP.csv" not in f_norm and "no_centroid" not in f_norm.lower() and f_norm not in candidates:
                candidates.append(f_norm)

    if candidates:
        # ลำดับความสำคัญ: ให้ all_assets_monthly_ ขึ้นก่อน แล้วเรียงตามเวลาแก้ไขล่าสุด (mtime)
        candidates.sort(key=lambda p: (
            1 if "all_assets_monthly_" in os.path.basename(p).lower() else 0,
            os.path.getmtime(p)
        ), reverse=True)
        return candidates[0]

    return None

def convert_csv_to_parquet(input_path=None, output_path="all_assets.parquet", exclude_unwanted=True, df=None, skip_project_clean=False):
    """
    ฟังก์ชันหลักในการแปลงไฟล์ CSV (หรือ in-memory DataFrame) เป็น Parquet
    """
    start_time = time.time()
    print("=" * 70, flush=True)
    print("🚀 เริ่มต้นกระบวนการแปลงไฟล์ CSV เป็น Parquet (Optimized for Streamlit Cloud)", flush=True)
    print("=" * 70, flush=True)

    total_csv_size = 0
    if df is not None:
        combined_df = df
        if input_path and os.path.exists(input_path):
            total_csv_size = os.path.getsize(input_path)
        print(f"📂 ใช้ข้อมูลจากหน่วยความจำโดยตรง (In-Memory Fast-Path): {len(combined_df):,d} แถว", flush=True)
    else:
        # 1. ค้นหาไฟล์ CSV เป้าหมาย
        target_file = find_best_input_csv(input_path)

        if not target_file or not os.path.exists(target_file):
            print("=" * 70, flush=True)
            print("❌ ไม่พบไฟล์ CSV รวมสำหรับแปลงข้อมูล", flush=True)
            print("=" * 70, flush=True)
            print("🔍 คำแนะนำ:", flush=True)
            print("   กรุณารันคำสั่งรวมไฟล์ CSV ก่อน โดยพิมพ์:", flush=True)
            print("   👉 python \"Py Scraper/merge_csv_monthly.py\"", flush=True)
            print("   จากนั้นค่อยรัน convert_csv_to_parquet.py อีกครั้ง", flush=True)
            print("=" * 70, flush=True)
            return False

        sz = os.path.getsize(target_file)
        print(f"📂 ไฟล์ CSV ที่พบ: {target_file}", flush=True)
        print(f"  [+] อ่าน {os.path.basename(target_file):<35s} | ขนาด: {sz/(1024*1024):.2f} MB", flush=True)

        # 2. อ่านไฟล์ CSV
        try:
            combined_df, enc = read_csv_safely(target_file)
            print(f"  [+] โหลดข้อมูลสำเร็จ: {len(combined_df):,d} แถว (Enc: {enc})", flush=True)
        except Exception as e:
            print(f"❌ ไม่สามารถอ่านไฟล์ {target_file}: {e}", flush=True)
            return False

        total_csv_size = sz
        print(f"\n📊 ข้อมูลดิบที่นำมาแปลง: {len(combined_df):,} แถว ({total_csv_size/(1024*1024):.2f} MB)", flush=True)

    # 3. ทำความสะอาดและ Optimize ข้อมูล
    clean_df = optimize_and_clean_dataframe(
        combined_df,
        exclude_unwanted=exclude_unwanted,
        skip_project_clean=skip_project_clean,
    )

    # 4. บันทึกเป็น Parquet ด้วยการบีบอัด ZSTD
    if not output_path:
        output_path = "all_assets.parquet"

    def _atomic_to_parquet(df_obj, target_path):
        target_dir = os.path.dirname(os.path.abspath(target_path)) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = f"{target_path}.tmp.{os.getpid()}.{threading.get_ident()}"
        try:
            df_obj.to_parquet(tmp_path, compression='zstd', index=False)
            os.replace(tmp_path, target_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    print(f"\n💾 กำลังบันทึกไฟล์ Parquet ความเร็วสูง (ZSTD Compression)...", flush=True)
    _atomic_to_parquet(clean_df, output_path)

    parquet_size = os.path.getsize(output_path)
    ram_usage = clean_df.memory_usage(deep=True).sum()
    elapsed = time.time() - start_time
    ratio_str = f" (ลดลง {(1 - parquet_size/total_csv_size)*100:.1f}%)" if total_csv_size > 0 else ""

    print("=" * 70, flush=True)
    print("🎉 แปลงไฟล์สำเร็จเรียบร้อย! (Conversion Completed)", flush=True)
    print("=" * 70, flush=True)
    print(f"📁 ไฟล์ผลลัพธ์หลัก (Output):   {os.path.abspath(output_path)} (มีครบทุกพิกัด + แท็ก is_centroid)", flush=True)
    print(f"📊 จำนวนรายการทั้งหมด:        {len(clean_df):,} รายการ", flush=True)
    print(f"📦 ขนาดไฟล์ Parquet:         {parquet_size / (1024*1024):.2f} MB{ratio_str}", flush=True)
    print(f"⚡ การใช้ Memory ใน RAM:     {ram_usage / (1024*1024):.2f} MB (เบามาก เหมาะกับ Streamlit Cloud)", flush=True)
    print(f"⏱️  เวลาที่ใช้ทั้งหมด:          {elapsed:.2f} วินาที", flush=True)
    print("=" * 70, flush=True)
    return True

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="สคริปต์แปลงและบีบอัดไฟล์ CSV เป็น Parquet สำหรับ NOVA Dashboard")
    parser.add_argument("-i", "--input", default=None, help="เส้นทางไฟล์ CSV หรือโฟลเดอร์ที่เก็บ CSV (ค่าเริ่มต้น: ค้นหาอัตโนมัติใน CSV_Output)")
    parser.add_argument("-o", "--output", default="all_assets.parquet", help="ชื่อไฟล์ Parquet ผลลัพธ์ (ค่าเริ่มต้น: 'all_assets.parquet')")
    parser.add_argument("--keep-all", action="store_true", help="เก็บข้อมูลทุกบริษัทไว้ทั้งหมดโดยไม่ตัด Taladnudbaan")
    
    args = parser.parse_args()
    
    # Run conversion
    ok = convert_csv_to_parquet(
        input_path=args.input,
        output_path=args.output,
        exclude_unwanted=not args.keep_all
    )
    sys.exit(0 if ok else 1)
