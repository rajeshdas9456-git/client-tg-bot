#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║                    AFFIE PANEL STORE - TELEGRAM BOT                     ║
║              Gaming Store with Auto API Key Delivery             ║
╚══════════════════════════════════════════════════════════════════╝

Features:
- Wallet System with UPI QR Payments
- Admin Payment Approval
- Dynamic Product Management
- Auto Key Generation via External API
- Order Tracking
- Referral System (2% Commission)
- Coupon System
- Full Admin Panel

Owner: @Acurateff
Store: ANIK STORE
"""

import os
import sys
import logging
import sqlite3
import json
import random
import string
import io
import requests
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timedelta

try:
    import psycopg2
    import psycopg2.extras
    HAS_PSYCOPG2 = True
except ImportError:
    psycopg2 = None
    HAS_PSYCOPG2 = False
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Dict, Any, List

import qrcode
from PIL import Image

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile, InputMediaPhoto
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, 
    MessageHandler, filters, ContextTypes
)

# ═══════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════

BOT_TOKEN = os.getenv("BOT_TOKEN", "9121512806:AAH4C1KeJSdsSYHYa1s5hJpuKmC2kigwCDE")
ADMIN_ID = int(os.getenv("ADMIN_ID", "6457616299"))
UPI_ID = os.getenv("UPI_ID", "8985751878@yesfam")
STORE_NAME = os.getenv("STORE_NAME", "AFFIE PANEL STORE")
OWNER_USERNAME = os.getenv("OWNER_USERNAME", "@Acurateff")
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@Acurateff")

# External API Configuration
API_URL = os.getenv("API_URL", "https://fflevel.in/api/external/panel/keygen")
API_HEADERS = {
    "X-API-Key": os.getenv("API_KEY", ""),
    "M-Key": os.getenv("M_KEY", ""),
}

# Supported API hours mapping
API_HOURS_MAP = {
    "1 Hour": 1,
    "3 Hours": 3,
    "6 Hours": 6,
    "12 Hours": 12,
    "1 Day": 24,
}

DB_NAME = "anik_store.db"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# DATABASE LAYER
# ═══════════════════════════════════════════════════════════════════

class Database:
    def __init__(self, db_name: str):
        self.db_name = db_name
        self.use_postgres = bool(DATABASE_URL)
        if self.use_postgres and not HAS_PSYCOPG2:
            raise RuntimeError("DATABASE_URL is set but psycopg2-binary is not installed!")
        self.init_db()
        self.seed_default_data()

    def _connect(self):
        if self.use_postgres:
            return psycopg2.connect(DATABASE_URL)
        conn = sqlite3.connect(self.db_name)
        conn.row_factory = sqlite3.Row
        return conn

    def _cursor(self, conn):
        if self.use_postgres:
            return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        return conn.cursor()

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.use_postgres else sql

    def _scalar(self, row, default=0):
        if row is None:
            return default
        if isinstance(row, dict):
            return next(iter(row.values()))
        return row[0]

    def _insert_id(self, c, sql: str, params: tuple) -> int:
        if self.use_postgres:
            c.execute(self._q(sql) + " RETURNING id", params)
            return c.fetchone()["id"]
        c.execute(sql, params)
        return c.lastrowid

    def init_db(self):
        conn = self._connect()
        c = self._cursor(conn)
        pk = "SERIAL PRIMARY KEY" if self.use_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"

        c.execute(f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk},
                telegram_id BIGINT UNIQUE NOT NULL,
                username TEXT,
                first_name TEXT,
                balance DECIMAL(10,2) DEFAULT 0,
                referral_code TEXT UNIQUE,
                referred_by INTEGER,
                referral_earnings DECIMAL(10,2) DEFAULT 0,
                total_orders INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute(f"""
            CREATE TABLE IF NOT EXISTS products (
                id {pk},
                name TEXT NOT NULL,
                group_name TEXT NOT NULL,
                description TEXT,
                image_file_id TEXT,
                status TEXT DEFAULT 'active',
                use_api INTEGER DEFAULT 1,
                api_version TEXT DEFAULT 'v2',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute(f"""
            CREATE TABLE IF NOT EXISTS product_plans (
                id {pk},
                product_id INTEGER NOT NULL,
                plan_name TEXT NOT NULL,
                price DECIMAL(10,2) NOT NULL,
                api_hours INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute(f"""
            CREATE TABLE IF NOT EXISTS orders (
                id {pk},
                order_id TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                plan_id INTEGER NOT NULL,
                plan_name TEXT NOT NULL,
                price DECIMAL(10,2) NOT NULL,
                key_code TEXT,
                android_id TEXT,
                api_response TEXT,
                status TEXT DEFAULT 'completed',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute(f"""
            CREATE TABLE IF NOT EXISTS transactions (
                id {pk},
                user_id INTEGER NOT NULL,
                type TEXT NOT NULL,
                amount DECIMAL(10,2) NOT NULL,
                utr TEXT,
                screenshot_file_id TEXT,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute(f"""
            CREATE TABLE IF NOT EXISTS coupons (
                id {pk},
                code TEXT UNIQUE NOT NULL,
                type TEXT NOT NULL,
                value DECIMAL(10,2) NOT NULL,
                expiry_date TIMESTAMP,
                usage_limit INTEGER DEFAULT 1,
                used_count INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        c.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        conn.commit()
        conn.close()

    def seed_default_data(self):
        conn = self._connect()
        c = self._cursor(conn)
        try:
            c.execute(self._q("SELECT id FROM products WHERE name = ?"), ("BALA MOD MENU",))
            if c.fetchone():
                conn.close()
                return
        except sqlite3.OperationalError:
            # Schema mismatch - recreate tables
            conn.close()
            self._recreate_tables()
            conn = self._connect()
            c = self._cursor(conn)

        product_id = self._insert_id(c, """
            INSERT INTO products (name, group_name, description, use_api, api_version)
            VALUES (?, ?, ?, ?, ?)
        """, (
            "BALA MOD MENU",
            "🎮 Gaming",
            "⚡ Fast Delivery\n🔒 Secure License Access\n💎 Reliable Service",
            1, "v2"
        ))

        plans = [
            ("1 Hour", 25, 1), ("3 Hours", 55, 3), ("6 Hours", 95, 6),
            ("12 Hours", 190, 12), ("1 Day", 290, 24),
        ]
        for plan_name, price, hours in plans:
            c.execute(self._q("""
                INSERT INTO product_plans (product_id, plan_name, price, api_hours)
                VALUES (?, ?, ?, ?)
            """), (product_id, plan_name, price, hours))

        conn.commit()
        conn.close()

    def _recreate_tables(self):
        """Drop and recreate all tables (use with caution - deletes data)."""
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("DROP TABLE IF EXISTS orders")
        c.execute("DROP TABLE IF EXISTS product_plans")
        c.execute("DROP TABLE IF EXISTS products")
        c.execute("DROP TABLE IF EXISTS transactions")
        c.execute("DROP TABLE IF EXISTS coupons")
        c.execute("DROP TABLE IF EXISTS users")
        conn.commit()
        conn.close()
        self.init_db()

    def get_user(self, telegram_id: int) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM users WHERE telegram_id = ?"), (telegram_id,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def create_user(self, telegram_id: int, username: str, first_name: str, referred_by: Optional[int] = None):
        code = self._generate_ref_code()
        conn = self._connect()
        c = self._cursor(conn)
        integrity_errors = (sqlite3.IntegrityError, psycopg2.IntegrityError) if HAS_PSYCOPG2 else (sqlite3.IntegrityError,)
        try:
            c.execute(self._q("""
                INSERT INTO users (telegram_id, username, first_name, referral_code, referred_by)
                VALUES (?, ?, ?, ?, ?)
            """), (telegram_id, username, first_name, code, referred_by))
            conn.commit()
        except integrity_errors:
            conn.rollback()
        conn.close()

    def update_balance(self, telegram_id: int, amount: float):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("UPDATE users SET balance = balance + ? WHERE telegram_id = ?"), (amount, telegram_id))
        conn.commit()
        conn.close()

    def get_user_by_id(self, user_id: int) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM users WHERE id = ?"), (user_id,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_user_by_ref(self, code: str) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM users WHERE referral_code = ?"), (code,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def add_referral_earnings(self, telegram_id: int, amount: float):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("UPDATE users SET referral_earnings = referral_earnings + ? WHERE telegram_id = ?"), (amount, telegram_id))
        conn.commit()
        conn.close()

    def increment_orders(self, telegram_id: int):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("UPDATE users SET total_orders = total_orders + 1 WHERE telegram_id = ?"), (telegram_id,))
        conn.commit()
        conn.close()

    def get_all_users(self, limit: int = 50, offset: int = 0) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM users ORDER BY created_at DESC LIMIT ? OFFSET ?"), (limit, offset))
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def count_users(self) -> int:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("SELECT COUNT(*) FROM users")
        result = self._scalar(c.fetchone(), 0)
        conn.close()
        return int(result)

    def get_products(self, group: Optional[str] = None) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        if group:
            c.execute(self._q("SELECT * FROM products WHERE group_name = ? AND status = 'active' ORDER BY id"), (group,))
        else:
            c.execute("SELECT * FROM products WHERE status = 'active' ORDER BY id")
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_product(self, product_id: int) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM products WHERE id = ?"), (product_id,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_product_plans(self, product_id: int) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM product_plans WHERE product_id = ? ORDER BY price"), (product_id,))
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_plan(self, plan_id: int) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM product_plans WHERE id = ?"), (plan_id,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def create_product(self, name: str, group: str, description: str, use_api: int = 1, api_version: str = "v2") -> int:
        conn = self._connect()
        c = self._cursor(conn)
        product_id = self._insert_id(c, """
            INSERT INTO products (name, group_name, description, use_api, api_version)
            VALUES (?, ?, ?, ?, ?)
        """, (name, group, description, use_api, api_version))
        conn.commit()
        conn.close()
        return product_id

    def add_product_plan(self, product_id: int, plan_name: str, price: float, api_hours: Optional[int] = None):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("""
            INSERT INTO product_plans (product_id, plan_name, price, api_hours)
            VALUES (?, ?, ?, ?)
        """), (product_id, plan_name, price, api_hours))
        conn.commit()
        conn.close()

    def delete_product(self, product_id: int):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("DELETE FROM product_plans WHERE product_id = ?"), (product_id,))
        c.execute(self._q("DELETE FROM products WHERE id = ?"), (product_id,))
        conn.commit()
        conn.close()

    def get_product_groups(self) -> List[str]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("SELECT DISTINCT group_name FROM products WHERE status = 'active'")
        rows = c.fetchall()
        conn.close()
        return [self._scalar(r) for r in rows]

    def create_order(self, order_id: str, user_id: int, product_id: int, plan_id: int, 
                     plan_name: str, price: float, key_code: Optional[str] = None,
                     android_id: Optional[str] = None, api_response: Optional[str] = None) -> str:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("""
            INSERT INTO orders (order_id, user_id, product_id, plan_id, plan_name, price, key_code, android_id, api_response)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """), (order_id, user_id, product_id, plan_id, plan_name, price, key_code, android_id, api_response))
        conn.commit()
        conn.close()
        return order_id

    def get_user_orders(self, user_id: int, status: Optional[str] = None) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        if status:
            c.execute(self._q("""
                SELECT o.*, p.name as product_name 
                FROM orders o JOIN products p ON o.product_id = p.id 
                WHERE o.user_id = ? AND o.status = ? ORDER BY o.created_at DESC
            """), (user_id, status))
        else:
            c.execute(self._q("""
                SELECT o.*, p.name as product_name 
                FROM orders o JOIN products p ON o.product_id = p.id 
                WHERE o.user_id = ? ORDER BY o.created_at DESC
            """), (user_id,))
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_all_orders(self, limit: int = 50) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("""
            SELECT o.*, p.name as product_name, u.username, u.telegram_id
            FROM orders o JOIN products p ON o.product_id = p.id 
            JOIN users u ON o.user_id = u.id ORDER BY o.created_at DESC LIMIT ?
        """), (limit,))
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_total_revenue(self) -> float:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("SELECT COALESCE(SUM(price), 0) FROM orders WHERE status = 'completed'")
        result = self._scalar(c.fetchone(), 0)
        conn.close()
        return float(result)

    def get_today_sales(self) -> float:
        conn = self._connect()
        c = self._cursor(conn)
        today = datetime.now().strftime("%Y-%m-%d")
        c.execute(self._q("SELECT COALESCE(SUM(price), 0) FROM orders WHERE status = 'completed' AND DATE(created_at) = ?"), (today,))
        result = self._scalar(c.fetchone(), 0)
        conn.close()
        return float(result)

    def create_transaction(self, user_id: int, amount: float, type_: str = "recharge") -> int:
        conn = self._connect()
        c = self._cursor(conn)
        tx_id = self._insert_id(c, "INSERT INTO transactions (user_id, type, amount) VALUES (?, ?, ?)", (user_id, type_, amount))
        conn.commit()
        conn.close()
        return tx_id

    def update_transaction(self, tx_id: int, screenshot: Optional[str] = None, utr: Optional[str] = None):
        conn = self._connect()
        c = self._cursor(conn)
        if screenshot:
            c.execute(self._q("UPDATE transactions SET screenshot_file_id = ? WHERE id = ?"), (screenshot, tx_id))
        if utr:
            c.execute(self._q("UPDATE transactions SET utr = ? WHERE id = ?"), (utr, tx_id))
        conn.commit()
        conn.close()

    def approve_transaction(self, tx_id: int):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("UPDATE transactions SET status = 'approved' WHERE id = ?"), (tx_id,))
        conn.commit()
        conn.close()

    def reject_transaction(self, tx_id: int):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("UPDATE transactions SET status = 'rejected' WHERE id = ?"), (tx_id,))
        conn.commit()
        conn.close()

    def get_transaction(self, tx_id: int) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM transactions WHERE id = ?"), (tx_id,))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def get_pending_transactions(self) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("""
            SELECT t.*, u.telegram_id, u.username
            FROM transactions t JOIN users u ON t.user_id = u.id
            WHERE t.status = 'pending' ORDER BY t.created_at DESC
        """)
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_total_pending_amount(self) -> float:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE status = 'pending'")
        result = self._scalar(c.fetchone(), 0)
        conn.close()
        return float(result)

    def get_coupon(self, code: str) -> Optional[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT * FROM coupons WHERE code = ? AND (expiry_date IS NULL OR expiry_date > CURRENT_TIMESTAMP)"), (code.upper(),))
        row = c.fetchone()
        conn.close()
        return dict(row) if row else None

    def use_coupon(self, code: str):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("UPDATE coupons SET used_count = used_count + 1 WHERE code = ?"), (code.upper(),))
        conn.commit()
        conn.close()

    def create_coupon(self, code: str, type_: str, value: float, expiry_days: Optional[int] = None, limit: int = 1):
        conn = self._connect()
        c = self._cursor(conn)
        expiry = None
        if expiry_days:
            expiry = (datetime.now() + timedelta(days=expiry_days)).strftime("%Y-%m-%d %H:%M:%S")
        c.execute(self._q("""
            INSERT INTO coupons (code, type, value, expiry_date, usage_limit)
            VALUES (?, ?, ?, ?, ?)
        """), (code.upper(), type_, value, expiry, limit))
        conn.commit()
        conn.close()

    def get_all_coupons(self) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("SELECT * FROM coupons ORDER BY created_at DESC")
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_all_products_admin(self) -> List[Dict]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute("SELECT * FROM products ORDER BY id")
        rows = c.fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def update_product(
        self,
        product_id: int,
        name: Optional[str] = None,
        group_name: Optional[str] = None,
        description: Optional[str] = None,
        status: Optional[str] = None,
        use_api: Optional[int] = None,
        api_version: Optional[str] = None,
    ):
        fields, params = [], []
        for col, val in [
            ("name", name),
            ("group_name", group_name),
            ("description", description),
            ("status", status),
            ("use_api", use_api),
            ("api_version", api_version),
        ]:
            if val is not None:
                fields.append(f"{col} = ?")
                params.append(val)
        if not fields:
            return
        params.append(product_id)
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q(f"UPDATE products SET {', '.join(fields)} WHERE id = ?"), tuple(params))
        conn.commit()
        conn.close()

    def update_plan(
        self,
        plan_id: int,
        plan_name: Optional[str] = None,
        price: Optional[float] = None,
        api_hours: Optional[int] = None,
    ):
        fields, params = [], []
        for col, val in [("plan_name", plan_name), ("price", price), ("api_hours", api_hours)]:
            if val is not None:
                fields.append(f"{col} = ?")
                params.append(val)
        if not fields:
            return
        params.append(plan_id)
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q(f"UPDATE product_plans SET {', '.join(fields)} WHERE id = ?"), tuple(params))
        conn.commit()
        conn.close()

    def delete_plan(self, plan_id: int):
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("DELETE FROM product_plans WHERE id = ?"), (plan_id,))
        conn.commit()
        conn.close()

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        conn = self._connect()
        c = self._cursor(conn)
        c.execute(self._q("SELECT value FROM settings WHERE key = ?"), (key,))
        row = c.fetchone()
        conn.close()
        return self._scalar(row, default) if row else default

    def set_setting(self, key: str, value: str):
        conn = self._connect()
        c = self._cursor(conn)
        if self.use_postgres:
            c.execute(
                "INSERT INTO settings (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, value),
            )
        else:
            c.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        conn.commit()
        conn.close()

    def _generate_ref_code(self) -> str:
        return "ANIK" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


db = Database(DB_NAME)


def load_settings_from_db():
    global STORE_NAME, UPI_ID, SUPPORT_USERNAME
    STORE_NAME = db.get_setting("store_name", STORE_NAME) or STORE_NAME
    UPI_ID = db.get_setting("upi_id", UPI_ID) or UPI_ID
    SUPPORT_USERNAME = db.get_setting("support_username", SUPPORT_USERNAME) or SUPPORT_USERNAME


load_settings_from_db()


# ═══════════════════════════════════════════════════════════════════
# UTILITY FUNCTIONS
# ═══════════════════════════════════════════════════════════════════

def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


def generate_order_id() -> str:
    return "".join(random.choices(string.digits, k=6))


def format_currency(amount) -> str:
    try:
        return f"₹{Decimal(str(amount)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"
    except:
        return f"₹{amount}"


def generate_upi_qr(amount: float) -> io.BytesIO:
    upi_url = f"upi://pay?pa={UPI_ID}&pn=ANIK%20STORE&am={amount}&cu=INR"
    qr = qrcode.make(upi_url)
    bio = io.BytesIO()
    qr.save(bio, "PNG")
    bio.seek(0)
    return bio


def get_main_menu(user_id: int) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton("🛒 Store", callback_data="store"),
         InlineKeyboardButton("💰 Wallet", callback_data="wallet")],
        [InlineKeyboardButton("📦 My Orders", callback_data="orders"),
         InlineKeyboardButton("👤 Profile", callback_data="profile")],
        [InlineKeyboardButton("🎁 Redeem Coupon", callback_data="redeem_coupon"),
         InlineKeyboardButton("📞 Support", callback_data="support")],
    ]
    if is_admin(user_id):
        buttons.append([InlineKeyboardButton("⚙️ Admin Panel", callback_data="admin")])
    return InlineKeyboardMarkup(buttons)


def get_back_button(to: str, text: str = "⬅️ Back") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton(text, callback_data=f"back:{to}")]])


async def safe_edit_message(query, text: str, reply_markup=None, parse_mode="HTML"):
    """Safely edit message text, handling photo messages."""
    try:
        await query.edit_message_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except Exception:
        # Message is a photo or media, delete and send new
        try:
            await query.message.delete()
        except Exception:
            pass
        await query.bot.send_message(
            chat_id=query.message.chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )



# ═══════════════════════════════════════════════════════════════════
# API INTEGRATION
# ═══════════════════════════════════════════════════════════════════

async def generate_key_via_api(hours: int, version: str = "v2", android_id: Optional[str] = None) -> Dict[str, Any]:
    payload = {"hours": hours}
    if version == "v1":
        payload["version"] = "v1"
        payload["android_id"] = android_id or "unknown"

    try:
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            lambda: requests.post(API_URL, headers=API_HEADERS, json=payload, timeout=30)
        )
        data = response.json()
        logger.info(f"API Response: {data}")
        return data
    except Exception as e:
        logger.error(f"API Error: {e}")
        return {"error": str(e)}


# ═══════════════════════════════════════════════════════════════════
# COMMAND HANDLERS
# ═══════════════════════════════════════════════════════════════════

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args

    referred_by = None
    if args and args[0].startswith("ref_"):
        ref_code = args[0].replace("ref_", "")
        ref_user = db.get_user_by_ref(ref_code)
        if ref_user and ref_user["telegram_id"] != user.id:
            referred_by = ref_user["id"]

    existing = db.get_user(user.id)
    if not existing:
        db.create_user(user.id, user.username, user.first_name, referred_by)

    welcome_text = f"""👋 Welcome to <b>{STORE_NAME}</b>

🛒 Your Trusted Gaming Services Store

⚡ Fast Delivery
🔒 Safe & Secure
💎 Premium Services

Please select an option below. 👇"""

    await update.message.reply_text(
        welcome_text,
        reply_markup=get_main_menu(user.id),
        parse_mode="HTML"
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = f"""📖 <b>Help Guide</b>

🛒 <b>Store</b> - Browse and buy gaming services
💰 <b>Wallet</b> - Add balance via UPI
📦 <b>Orders</b> - View your purchase history
👤 <b>Profile</b> - View stats and referral link
🎁 <b>Coupons</b> - Redeem discount codes

💳 <b>How to add balance?</b>
1. Go to Wallet → Add Balance
2. Select or enter amount
3. Pay via UPI to <code>{UPI_ID}</code>
4. Upload screenshot and enter UTR
5. Admin will approve within 10-30 min

📞 Support: {SUPPORT_USERNAME}"""

    await update.message.reply_text(text, parse_mode="HTML")


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text("❌ Unauthorized! Admin only.")
        return

    await update.message.reply_text(
        "⚙️ <b>Admin Panel</b>\n\nWelcome to the admin dashboard.",
        reply_markup=get_admin_keyboard(),
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════════════
# CALLBACK HANDLER
# ═══════════════════════════════════════════════════════════════════

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    user_id = update.effective_user.id
    user = db.get_user(user_id)

    if not user:
        db.create_user(user_id, update.effective_user.username, update.effective_user.first_name)
        user = db.get_user(user_id)

    # ─── Navigation ───
    if data == "store":
        await show_store(query, user_id)
    elif data.startswith("store_cat:"):
        group = data.replace("store_cat:", "")
        await show_store_category(query, group)
    elif data.startswith("prod:"):
        product_id = int(data.replace("prod:", ""))
        await show_product(query, product_id)
    elif data.startswith("buy:"):
        parts = data.replace("buy:", "").split(":")
        product_id, plan_id = int(parts[0]), int(parts[1])
        await initiate_purchase(query, context, user, product_id, plan_id)
    elif data.startswith("confirm_buy:"):
        parts = data.replace("confirm_buy:", "").split(":")
        product_id, plan_id = int(parts[0]), int(parts[1])
        android_id = context.user_data.pop("android_id", None)
        await process_purchase(query, context, user, product_id, plan_id, android_id)
    elif data == "wallet":
        await show_wallet(query, user)
    elif data == "add_balance":
        await ask_amount(query, context)
    elif data.startswith("amount:"):
        amt = data.replace("amount:", "")
        if amt == "custom":
            context.user_data["state"] = "await_amount"
            await query.edit_message_text(
                "💳 Enter amount to add (minimum ₹10):",
                reply_markup=get_back_button("wallet")
            )
        else:
            await show_payment_details(query, context, float(amt))
    elif data == "orders":
        await show_orders(query, user)
    elif data == "profile":
        await show_profile(query, user, context.bot.username)
    elif data == "support":
        await show_support(query)
    elif data == "redeem_coupon":
        context.user_data["state"] = "await_coupon"
        await query.edit_message_text(
            "🎁 Enter coupon code:",
            reply_markup=get_back_button("main")
        )
    elif data == "referral":
        await show_referral(query, user, context.bot.username)
    elif data.startswith("back:"):
        dest = data.replace("back:", "")
        if dest == "main":
            await safe_edit_message(
                query,
                f"👋 Welcome to <b>{STORE_NAME}</b>\n\nSelect an option:",
                reply_markup=get_main_menu(user_id),
                parse_mode="HTML"
            )
        elif dest == "store":
            await show_store(query, user_id)
        elif dest == "wallet":
            await show_wallet(query, user)
        elif dest == "orders":
            await show_orders(query, user)
        elif dest == "profile":
            await show_profile(query, user, context.bot.username)
        elif dest == "admin":
            await show_admin(query)

    elif data.startswith("prod_group:"):
        group = data.replace("prod_group:", "")
        context.user_data["prod_group"] = group
        context.user_data["state"] = "await_prod_plans"
        await query.edit_message_text(
            f"Step 3/4: Enter plans for <b>{context.user_data['prod_name']}</b>\n\n"
            f"Format (one per line):\n"
            f"<code>1 Hour = 25</code>\n"
            f"<code>3 Hours = 55</code>\n"
            f"<code>1 Day = 290</code>",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
            ]),
            parse_mode="HTML"
        )

    # ─── Admin Panel ───
    elif data == "admin":
        await show_admin(query)
    elif data == "admin_dashboard":
        await show_admin_dashboard(query)
    elif data == "admin_users":
        await show_admin_users(query)
    elif data == "admin_orders":
        await show_admin_orders(query)
    elif data == "admin_wallet_reqs":
        await show_admin_wallet_requests(query, context)
    elif data.startswith("approve_tx:"):
        tx_id = int(data.replace("approve_tx:", ""))
        await approve_transaction(query, context, tx_id)
    elif data.startswith("reject_tx:"):
        tx_id = int(data.replace("reject_tx:", ""))
        await reject_transaction(query, context, tx_id)
    elif data == "admin_products":
        await show_admin_products(query)
    elif data == "admin_add_product":
        await start_add_product(query, context)
    elif data.startswith("admin_prod:"):
        product_id = int(data.replace("admin_prod:", ""))
        await show_admin_product_detail(query, product_id)
    elif data.startswith("edit_prod_name:"):
        product_id = int(data.replace("edit_prod_name:", ""))
        await start_edit_product_field(query, context, product_id, "name")
    elif data.startswith("edit_prod_desc:"):
        product_id = int(data.replace("edit_prod_desc:", ""))
        await start_edit_product_field(query, context, product_id, "desc")
    elif data.startswith("toggle_prod_status:"):
        product_id = int(data.replace("toggle_prod_status:", ""))
        await toggle_product_status(query, product_id)
    elif data.startswith("toggle_prod_api:"):
        product_id = int(data.replace("toggle_prod_api:", ""))
        await toggle_product_api(query, product_id)
    elif data.startswith("admin_prod_plans:"):
        product_id = int(data.replace("admin_prod_plans:", ""))
        await show_admin_product_plans(query, product_id)
    elif data.startswith("admin_add_plan:"):
        product_id = int(data.replace("admin_add_plan:", ""))
        await start_add_plan(query, context, product_id)
    elif data.startswith("admin_plan:"):
        parts = data.replace("admin_plan:", "").split(":")
        await show_admin_plan_detail(query, int(parts[0]), int(parts[1]))
    elif data.startswith("edit_plan_name:"):
        parts = data.replace("edit_plan_name:", "").split(":")
        await start_edit_plan_field(query, context, int(parts[0]), int(parts[1]), "name")
    elif data.startswith("edit_plan_price:"):
        parts = data.replace("edit_plan_price:", "").split(":")
        await start_edit_plan_field(query, context, int(parts[0]), int(parts[1]), "price")
    elif data.startswith("edit_plan_hours:"):
        parts = data.replace("edit_plan_hours:", "").split(":")
        await start_edit_plan_field(query, context, int(parts[0]), int(parts[1]), "hours")
    elif data.startswith("del_plan:"):
        parts = data.replace("del_plan:", "").split(":")
        await delete_plan_action(query, int(parts[0]), int(parts[1]))
    elif data.startswith("del_prod:"):
        product_id = int(data.replace("del_prod:", ""))
        await delete_product(query, product_id)
    elif data == "admin_settings":
        await show_admin_settings(query)
    elif data.startswith("edit_setting:"):
        key = data.replace("edit_setting:", "")
        await start_edit_setting(query, context, key)
    elif data == "admin_coupons":
        await show_admin_coupons(query)
    elif data == "admin_add_coupon":
        await start_add_coupon(query, context)
    elif data == "admin_broadcast":
        await start_broadcast(query, context)
    elif data == "admin_add_balance":
        await start_admin_add_balance(query, context)
    elif data == "cancel_action":
        context.user_data.clear()
        await safe_edit_message(
            query,
            "❌ Action cancelled.",
            reply_markup=get_main_menu(user_id)
        )


# ═══════════════════════════════════════════════════════════════════
# STORE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════

async def show_store(query, user_id: int):
    groups = db.get_product_groups()
    if not groups:
        await query.edit_message_text(
            "🛒 Store is currently empty. Check back later!",
            reply_markup=get_back_button("main")
        )
        return

    buttons = []
    for group in groups:
        buttons.append([InlineKeyboardButton(group, callback_data=f"store_cat:{group}")])
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="back:main")])

    await query.edit_message_text(
        f"🛒 <b>{STORE_NAME}</b> - Select Category",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def show_store_category(query, group: str):
    products = db.get_products(group)
    if not products:
        await query.edit_message_text(
            "No products in this category.",
            reply_markup=get_back_button("store")
        )
        return

    buttons = []
    for prod in products:
        buttons.append([InlineKeyboardButton(prod["name"], callback_data=f"prod:{prod['id']}")])
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="back:store")])

    await query.edit_message_text(
        f"{group}\n\nSelect a product:",
        reply_markup=InlineKeyboardMarkup(buttons)
    )


async def show_product(query, product_id: int):
    product = db.get_product(product_id)
    if not product:
        await query.edit_message_text("Product not found.", reply_markup=get_back_button("store"))
        return

    plans = db.get_product_plans(product_id)
    if not plans:
        await query.edit_message_text("No plans available.", reply_markup=get_back_button("store"))
        return

    desc = product["description"] or ""
    text = f"📦 <b>{product['name']}</b>\n\n{desc}\n\n<b>Available Plans:</b>"

    buttons = []
    for plan in plans:
        btn_text = f"🛒 {plan['plan_name']} - {format_currency(plan['price'])}"
        buttons.append([InlineKeyboardButton(btn_text, callback_data=f"buy:{product_id}:{plan['id']}")])
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="back:store")])

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def initiate_purchase(query, context, user, product_id: int, plan_id: int):
    product = db.get_product(product_id)
    plan = db.get_plan(plan_id)

    if not product or not plan:
        await query.edit_message_text("❌ Invalid product or plan.", reply_markup=get_back_button("store"))
        return

    balance = float(user["balance"])
    price = float(plan["price"])

    if balance < price:
        await query.edit_message_text(
            f"❌ <b>Insufficient Balance!</b>\n\n"
            f"💰 Required: {format_currency(price)}\n"
            f"💳 Your Balance: {format_currency(balance)}\n\n"
            f"Please add balance first.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("💳 Add Balance", callback_data="add_balance")],
                [InlineKeyboardButton("⬅️ Back", callback_data=f"prod:{product_id}")]
            ]),
            parse_mode="HTML"
        )
        return

    # For v1 API, ask for android_id
    if product["use_api"] and product["api_version"] == "v1":
        context.user_data["pending_purchase"] = {"product_id": product_id, "plan_id": plan_id}
        context.user_data["state"] = "await_android_id"
        await query.edit_message_text(
            f"📱 <b>{product['name']}</b> - {plan['plan_name']}\n\n"
            f"This product requires your Android ID.\n"
            f"Please send your Android ID now:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
            ]),
            parse_mode="HTML"
        )
        return

    await query.edit_message_text(
        f"📦 <b>ORDER SUMMARY</b>\n\n"
        f"🎮 Product: {product['name']}\n"
        f"📋 Plan: {plan['plan_name']}\n"
        f"💰 Price: {format_currency(price)}\n"
        f"💳 Balance After: {format_currency(balance - price)}\n\n"
        f"Do you want to confirm?",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Confirm Order", callback_data=f"confirm_buy:{product_id}:{plan_id}")],
            [InlineKeyboardButton("❌ Cancel", callback_data=f"prod:{product_id}")]
        ]),
        parse_mode="HTML"
    )


async def process_purchase(query, context, user, product_id: int, plan_id: int, android_id: str = None):
    product = db.get_product(product_id)
    plan = db.get_plan(plan_id)

    if not product or not plan:
        await query.edit_message_text("❌ Error: Product/Plan not found.")
        return

    balance = float(user["balance"])
    price = float(plan["price"])

    if balance < price:
        await query.edit_message_text("❌ Insufficient balance.", reply_markup=get_back_button("store"))
        return

    db.update_balance(user["telegram_id"], -price)
    await query.edit_message_text("⏳ Processing your order... Please wait.")

    try:
        if product["use_api"]:
            api_hours = plan.get("api_hours")
            if not api_hours:
                api_hours = API_HOURS_MAP.get(plan["plan_name"], 1)

            api_data = await generate_key_via_api(
                hours=api_hours,
                version=product.get("api_version", "v2"),
                android_id=android_id
            )

            if api_data.get("error"):
                raise Exception(api_data["error"])

            key_code = None
            if "key" in api_data:
                key_code = api_data["key"]
            elif "data" in api_data and isinstance(api_data["data"], dict):
                key_code = api_data["data"].get("key")
            elif "license" in api_data:
                key_code = api_data["license"]

            if not key_code:
                for k, v in api_data.items():
                    if isinstance(v, str) and len(v) > 10:
                        key_code = v
                        break

            if not key_code:
                raise Exception("No key received from API")

            order_id = generate_order_id()
            db.create_order(
                order_id=order_id,
                user_id=user["id"],
                product_id=product_id,
                plan_id=plan_id,
                plan_name=plan["plan_name"],
                price=price,
                key_code=key_code,
                android_id=android_id,
                api_response=json.dumps(api_data)
            )
            db.increment_orders(user["telegram_id"])

            # Referral commission (2%)
            if user["referred_by"]:
                ref_user = db.get_user(user["referred_by"])
                if ref_user:
                    commission = price * 0.02
                    db.add_referral_earnings(ref_user["telegram_id"], commission)

            await query.edit_message_text(
                f"✅ <b>ORDER COMPLETED</b>\n\n"
                f"🎮 Product: {product['name']}\n"
                f"📋 Plan: {plan['plan_name']}\n"
                f"🆔 Order ID: #{order_id}\n\n"
                f"🔑 <b>YOUR KEY:</b>\n<code>{key_code}</code>\n\n"
                f"📞 Support: {SUPPORT_USERNAME}\n"
                f"🚀 Thank you for purchasing from {STORE_NAME}!",
                reply_markup=get_main_menu(user["telegram_id"]),
                parse_mode="HTML"
            )

            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=f"💰 <b>NEW SALE!</b>\n\n"
                     f"🎮 Product: {product['name']}\n"
                     f"📋 Plan: {plan['plan_name']}\n"
                     f"💰 Amount: {format_currency(price)}\n"
                     f"👤 User: @{user.get('username') or user['telegram_id']}\n"
                     f"🆔 User ID: {user['telegram_id']}",
                parse_mode="HTML"
            )
        else:
            await query.edit_message_text(
                "❌ This product is not configured for auto-delivery. Contact support.",
                reply_markup=get_back_button("store")
            )
            db.update_balance(user["telegram_id"], price)

    except Exception as e:
        logger.error(f"Purchase error: {e}")
        db.update_balance(user["telegram_id"], price)
        await query.edit_message_text(
            f"❌ <b>Order Failed</b>\n\n"
            f"Error: {str(e)}\n"
            f"Your balance has been refunded.\n\n"
            f"Please try again or contact {SUPPORT_USERNAME}",
            reply_markup=get_back_button("store"),
            parse_mode="HTML"
        )

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=f"⚠️ <b>ORDER FAILED</b>\n\n"
                 f"User: @{user.get('username') or user['telegram_id']}\n"
                 f"Product: {product['name']}\n"
                 f"Error: {str(e)}"
        )


# ═══════════════════════════════════════════════════════════════════
# WALLET FUNCTIONS
# ═══════════════════════════════════════════════════════════════════

async def show_wallet(query, user):
    balance = float(user["balance"])
    text = f"""💰 <b>Wallet</b>

Current Balance: {format_currency(balance)}

Select an option:"""

    buttons = [
        [InlineKeyboardButton("💳 Add Balance", callback_data="add_balance")],
        [InlineKeyboardButton("📜 Transaction History", callback_data="wallet_history")],
        [InlineKeyboardButton("🎁 Redeem Coupon", callback_data="redeem_coupon")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back:main")]
    ]

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def ask_amount(query, context):
    buttons = [
        [InlineKeyboardButton("₹50", callback_data="amount:50"),
         InlineKeyboardButton("₹100", callback_data="amount:100"),
         InlineKeyboardButton("₹200", callback_data="amount:200")],
        [InlineKeyboardButton("₹500", callback_data="amount:500"),
         InlineKeyboardButton("₹1000", callback_data="amount:1000"),
         InlineKeyboardButton("Custom", callback_data="amount:custom")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back:wallet")]
    ]

    await query.edit_message_text(
        "💳 <b>Add Balance</b>\n\nSelect amount (minimum ₹10):",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def show_payment_details(query, context, amount: float):
    if amount < 10:
        await query.answer("Minimum amount is ₹10!", show_alert=True)
        return

    context.user_data["recharge_amount"] = amount
    context.user_data["state"] = "await_screenshot"

    qr_bio = generate_upi_qr(amount)

    text = f"""💳 <b>Payment Details</b>

Amount: {format_currency(amount)}
UPI ID: <code>{UPI_ID}</code>

✅ Steps:
1. Scan QR or pay to UPI ID
2. Save screenshot
3. Upload screenshot here
4. Enter UTR Number

⏳ Payment will be approved within 10-30 minutes."""

    try:
        await query.edit_message_media(
            media=InputMediaPhoto(media=InputFile(qr_bio, filename="payment_qr.png"), caption=text, parse_mode="HTML"),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
            ])
        )
    except Exception:
        await query.message.delete()
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=InputFile(qr_bio, filename="payment_qr.png"),
            caption=text,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
            ]),
            parse_mode="HTML"
        )


# ═══════════════════════════════════════════════════════════════════
# PROFILE & ORDERS
# ═══════════════════════════════════════════════════════════════════

async def show_profile(query, user, bot_username: str):
    created = user["created_at"]
    if isinstance(created, str):
        created = datetime.strptime(created, "%Y-%m-%d %H:%M:%S")

    text = f"""👤 <b>Profile</b>

🆔 User ID: <code>{user['telegram_id']}</code>
👤 Username: @{user.get('username') or 'N/A'}
💰 Balance: {format_currency(user['balance'])}
📦 Total Orders: {user['total_orders']}
🎁 Referral Earnings: {format_currency(user['referral_earnings'])}
📅 Joined: {created.strftime('%d %b %Y')}

🔗 Referral Code: <code>{user['referral_code']}</code>
🔗 Link: https://t.me/{bot_username}?start=ref_{user['referral_code']}"""

    buttons = [
        [InlineKeyboardButton("➕ Add Balance", callback_data="add_balance")],
        [InlineKeyboardButton("📦 Order History", callback_data="orders")],
        [InlineKeyboardButton("🎁 Redeem Coupon", callback_data="redeem_coupon")],
        [InlineKeyboardButton("🔗 Referral", callback_data="referral")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back:main")]
    ]

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def show_orders(query, user):
    orders = db.get_user_orders(user["id"])

    if not orders:
        await query.edit_message_text(
            "📦 You have no orders yet.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🛒 Browse Store", callback_data="store")],
                [InlineKeyboardButton("⬅️ Back", callback_data="back:main")]
            ])
        )
        return

    text = "📦 <b>My Orders</b>\n\n"
    for order in orders[:10]:
        created = order["created_at"]
        if isinstance(created, str):
            created = datetime.strptime(created, "%Y-%m-%d %H:%M:%S")
        text += f"🆔 #{order['order_id']} | {order['product_name']}\n"
        text += f"   📋 {order['plan_name']} | {format_currency(order['price'])}\n"
        text += f"   📅 {created.strftime('%d %b %Y, %I:%M %p')}\n\n"

    await query.edit_message_text(
        text,
        reply_markup=get_back_button("profile"),
        parse_mode="HTML"
    )


async def show_support(query):
    text = f"""📞 <b>Support</b>

Need help? Contact us:
👤 {SUPPORT_USERNAME}

⏰ Response time: 10-30 minutes

For quick help, describe your issue clearly."""

    await query.edit_message_text(
        text,
        reply_markup=get_back_button("main")
    )


async def show_referral(query, user, bot_username: str):
    text = f"""🎁 <b>Referral Program</b>

Invite friends and earn <b>2% commission</b> on every purchase they make!

🔗 Your Link:
<code>https://t.me/{bot_username}?start=ref_{user['referral_code']}</code>

💰 Total Earnings: {format_currency(user['referral_earnings'])}

Share your link and start earning!"""

    await query.edit_message_text(
        text,
        reply_markup=get_back_button("profile"),
        parse_mode="HTML"
    )



# ═══════════════════════════════════════════════════════════════════
# ADMIN PANEL
# ═══════════════════════════════════════════════════════════════════

def get_admin_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton("📊 Dashboard", callback_data="admin_dashboard")],
        [InlineKeyboardButton("👥 Users", callback_data="admin_users"),
         InlineKeyboardButton("📦 Orders", callback_data="admin_orders")],
        [InlineKeyboardButton("💰 Wallet Requests", callback_data="admin_wallet_reqs")],
        [InlineKeyboardButton("🛍️ Products & Plans", callback_data="admin_products"),
         InlineKeyboardButton("🎁 Coupons", callback_data="admin_coupons")],
        [InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"),
         InlineKeyboardButton("➕ Add Balance", callback_data="admin_add_balance")],
        [InlineKeyboardButton("⚙️ Bot Settings", callback_data="admin_settings")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back:main")]
    ]
    return InlineKeyboardMarkup(buttons)


async def show_admin(query):
    if not is_admin(query.from_user.id):
        await query.answer("Unauthorized!", show_alert=True)
        return

    text = f"""⚙️ <b>Admin Panel</b>

Welcome to the admin dashboard."""

    await query.edit_message_text(
        text,
        reply_markup=get_admin_keyboard(),
        parse_mode="HTML"
    )


async def show_admin_dashboard(query):
    if not is_admin(query.from_user.id):
        return

    total_users = db.count_users()
    total_revenue = db.get_total_revenue()
    total_orders = len(db.get_all_orders(99999))
    pending_amount = db.get_total_pending_amount()
    today_sales = db.get_today_sales()
    pending_tx = len(db.get_pending_transactions())

    text = f"""📊 <b>Dashboard</b>

👥 Total Users: {total_users}
💰 Total Revenue: {format_currency(total_revenue)}
📦 Total Orders: {total_orders}
💳 Pending Payments: {pending_tx} (₹{pending_amount:.0f})
📈 Today\'s Sales: {format_currency(today_sales)}"""

    await query.edit_message_text(
        text,
        reply_markup=get_back_button("admin")
    )


async def show_admin_users(query):
    if not is_admin(query.from_user.id):
        return

    users = db.get_all_users(limit=20)
    text = "👥 <b>Recent Users</b>\n\n"

    for u in users:
        text += f"🆔 {u['telegram_id']} | @{u.get('username') or 'N/A'}\n"
        text += f"   💰 {format_currency(u['balance'])} | 📦 {u['total_orders']} orders\n\n"

    await query.edit_message_text(
        text,
        reply_markup=get_back_button("admin")
    )


async def show_admin_orders(query):
    if not is_admin(query.from_user.id):
        return

    orders = db.get_all_orders(limit=20)
    text = "📦 <b>Recent Orders</b>\n\n"

    for o in orders:
        created = o["created_at"]
        if isinstance(created, str):
            created = datetime.strptime(created, "%Y-%m-%d %H:%M:%S")
        text += f"🆔 #{o['order_id']} | {o['product_name']}\n"
        text += f"   👤 @{o.get('username') or o['telegram_id']}\n"
        text += f"   💰 {format_currency(o['price'])} | {created.strftime('%d %b %H:%M')}\n\n"

    await query.edit_message_text(
        text,
        reply_markup=get_back_button("admin")
    )


async def show_admin_wallet_requests(query, context):
    if not is_admin(query.from_user.id):
        return

    txs = db.get_pending_transactions()
    if not txs:
        await query.edit_message_text(
            "✅ No pending wallet requests.",
            reply_markup=get_back_button("admin")
        )
        return

    await query.edit_message_text(
        f"📨 Showing {len(txs[:5])} pending requests...",
        reply_markup=get_back_button("admin")
    )

    for tx in txs[:5]:
        created = tx["created_at"]
        if isinstance(created, str):
            created = datetime.strptime(created, "%Y-%m-%d %H:%M:%S")

        text = f"""💳 <b>PAYMENT REQUEST</b>

👤 User: @{tx.get('username') or 'N/A'}
🆔 User ID: <code>{tx['telegram_id']}</code>
💰 Amount: {format_currency(tx['amount'])}
🔢 UTR: <code>{tx.get('utr') or 'N/A'}</code>
🕐 Time: {created.strftime('%d %b %Y, %I:%M %p')}"""

        buttons = [
            [InlineKeyboardButton("✅ Approve", callback_data=f"approve_tx:{tx['id']}"),
             InlineKeyboardButton("❌ Reject", callback_data=f"reject_tx:{tx['id']}")]
        ]

        if tx.get("screenshot_file_id"):
            await context.bot.send_photo(
                chat_id=query.message.chat_id,
                photo=tx["screenshot_file_id"],
                caption=text,
                reply_markup=InlineKeyboardMarkup(buttons),
                parse_mode="HTML"
            )
        else:
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text=text,
                reply_markup=InlineKeyboardMarkup(buttons),
                parse_mode="HTML"
            )


async def approve_transaction(query, context, tx_id: int):
    if not is_admin(query.from_user.id):
        await query.answer("Unauthorized!", show_alert=True)
        return

    tx = db.get_transaction(tx_id)
    if not tx or tx["status"] != "pending":
        await query.answer("Transaction not found or already processed!", show_alert=True)
        return

    # Get user by internal user_id to get telegram_id
    user_row = db.get_user_by_id(tx["user_id"])
    if not user_row:
        await query.answer("User not found!", show_alert=True)
        return

    telegram_id = user_row["telegram_id"]

    db.approve_transaction(tx_id)
    db.update_balance(telegram_id, float(tx["amount"]))

    try:
        await context.bot.send_message(
            chat_id=telegram_id,
            text=f"✅ <b>PAYMENT APPROVED</b>\n\n"
                 f"💰 {format_currency(tx['amount'])} added to your wallet successfully!\n"
                 f"Thank you for choosing {STORE_NAME}.",
            parse_mode="HTML"
        )
    except Exception as e:
        logger.error(f"Failed to notify user {telegram_id}: {e}")

    await safe_edit_message(
        query,
        f"✅ Transaction #{tx_id} approved.\n{format_currency(tx['amount'])} added to user.",
        reply_markup=get_back_button("admin")
    )


async def reject_transaction(query, context, tx_id: int):
    if not is_admin(query.from_user.id):
        await query.answer("Unauthorized!", show_alert=True)
        return

    tx = db.get_transaction(tx_id)
    if not tx or tx["status"] != "pending":
        await query.answer("Transaction not found or already processed!", show_alert=True)
        return

    user_row = db.get_user_by_id(tx["user_id"])
    telegram_id = user_row["telegram_id"] if user_row else None

    db.reject_transaction(tx_id)

    if telegram_id:
        try:
            await context.bot.send_message(
                chat_id=telegram_id,
                text=f"❌ <b>PAYMENT REJECTED</b>\n\n"
                     f"Your payment of {format_currency(tx['amount'])} was rejected.\n"
                     f"Please contact {SUPPORT_USERNAME} for assistance."
            )
        except Exception as e:
            logger.error(f"Failed to notify user {telegram_id}: {e}")

    await safe_edit_message(
        query,
        f"❌ Transaction #{tx_id} rejected.",
        reply_markup=get_back_button("admin")
    )


async def show_admin_products(query):
    if not is_admin(query.from_user.id):
        return

    products = db.get_all_products_admin()
    text = "🛍️ <b>Products & Panels</b>\n\nSelect a product to edit name, description, price, or time:"

    buttons = []
    for p in products:
        status_icon = "🟢" if p["status"] == "active" else "🔴"
        buttons.append([
            InlineKeyboardButton(f"{status_icon} {p['name']} ({p['group_name']})", callback_data=f"admin_prod:{p['id']}")
        ])

    buttons.append([InlineKeyboardButton("➕ Add Product", callback_data="admin_add_product")])
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data="back:admin")])

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def show_admin_product_detail(query, product_id: int):
    if not is_admin(query.from_user.id):
        return

    product = db.get_product(product_id)
    if not product:
        await query.answer("Product not found!", show_alert=True)
        await show_admin_products(query)
        return

    plans = db.get_product_plans(product_id)
    api_mode = f"API ({product.get('api_version', 'v2')})" if product.get("use_api") else "Manual"
    plan_lines = "\n".join(
        f"  • {pl['plan_name']} — {format_currency(pl['price'])} ({pl.get('api_hours') or 0}h)"
        for pl in plans
    ) or "  No plans"

    text = (
        f"📦 <b>{product['name']}</b>\n\n"
        f"📂 Category: {product['group_name']}\n"
        f"📌 Status: <b>{product['status']}</b>\n"
        f"🔌 Mode: <b>{api_mode}</b>\n"
        f"📝 Description:\n{product.get('description') or 'N/A'}\n\n"
        f"📋 <b>Plans:</b>\n{plan_lines}"
    )

    buttons = [
        [InlineKeyboardButton("✏️ Edit Name", callback_data=f"edit_prod_name:{product_id}"),
         InlineKeyboardButton("📝 Edit Description", callback_data=f"edit_prod_desc:{product_id}")],
        [InlineKeyboardButton("💰 Edit Plans (Price/Time)", callback_data=f"admin_prod_plans:{product_id}")],
        [InlineKeyboardButton("🔄 Toggle Status", callback_data=f"toggle_prod_status:{product_id}"),
         InlineKeyboardButton("🔌 Switch API Mode", callback_data=f"toggle_prod_api:{product_id}")],
        [InlineKeyboardButton("🗑️ Delete Product", callback_data=f"del_prod:{product_id}")],
        [InlineKeyboardButton("⬅️ Back", callback_data="admin_products")]
    ]

    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="HTML")


async def start_edit_product_field(query, context, product_id: int, field: str):
    if not is_admin(query.from_user.id):
        return
    context.user_data["edit_prod_id"] = product_id
    context.user_data["state"] = f"await_edit_prod_{field}"
    label = "new Product Name" if field == "name" else "new Product Description (send '-' to clear)"
    await query.edit_message_text(
        f"✏️ Send {label}:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]]),
        parse_mode="HTML"
    )


async def toggle_product_status(query, product_id: int):
    if not is_admin(query.from_user.id):
        return
    product = db.get_product(product_id)
    if not product:
        return
    new_status = "inactive" if product["status"] == "active" else "active"
    db.update_product(product_id, status=new_status)
    await query.answer(f"Status: {new_status}")
    await show_admin_product_detail(query, product_id)


async def toggle_product_api(query, product_id: int):
    if not is_admin(query.from_user.id):
        return
    product = db.get_product(product_id)
    if not product:
        return
    if product.get("use_api") and product.get("api_version") == "v2":
        db.update_product(product_id, use_api=1, api_version="v1")
        label = "API v1 (Android ID)"
    elif product.get("use_api") and product.get("api_version") == "v1":
        db.update_product(product_id, use_api=0, api_version="v2")
        label = "Manual"
    else:
        db.update_product(product_id, use_api=1, api_version="v2")
        label = "API v2"
    await query.answer(f"Mode: {label}")
    await show_admin_product_detail(query, product_id)


async def show_admin_product_plans(query, product_id: int):
    if not is_admin(query.from_user.id):
        return
    product = db.get_product(product_id)
    plans = db.get_product_plans(product_id)
    if not product:
        await show_admin_products(query)
        return

    buttons = []
    for pl in plans:
        hrs = pl.get("api_hours") or 0
        buttons.append([
            InlineKeyboardButton(
                f"📋 {pl['plan_name']} | {format_currency(pl['price'])} | {hrs}h",
                callback_data=f"admin_plan:{product_id}:{pl['id']}"
            )
        ])
    buttons.append([InlineKeyboardButton("➕ Add New Plan", callback_data=f"admin_add_plan:{product_id}")])
    buttons.append([InlineKeyboardButton("⬅️ Back", callback_data=f"admin_prod:{product_id}")])

    await query.edit_message_text(
        f"📋 <b>Plans for {product['name']}</b>\n\nSelect a plan to edit price or time:",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def show_admin_plan_detail(query, product_id: int, plan_id: int):
    if not is_admin(query.from_user.id):
        return
    plan = db.get_plan(plan_id)
    if not plan:
        await query.answer("Plan not found!", show_alert=True)
        await show_admin_product_plans(query, product_id)
        return

    text = (
        f"📋 <b>Plan Details</b>\n\n"
        f"🏷️ Name: <b>{plan['plan_name']}</b>\n"
        f"💰 Price: <b>{format_currency(plan['price'])}</b>\n"
        f"⏱️ API Time (Hours): <b>{plan.get('api_hours') or 'Auto'}</b>"
    )
    buttons = [
        [InlineKeyboardButton("🏷️ Edit Name", callback_data=f"edit_plan_name:{product_id}:{plan_id}"),
         InlineKeyboardButton("💰 Edit Price", callback_data=f"edit_plan_price:{product_id}:{plan_id}")],
        [InlineKeyboardButton("⏱️ Edit Time (Hours)", callback_data=f"edit_plan_hours:{product_id}:{plan_id}"),
         InlineKeyboardButton("🗑️ Delete Plan", callback_data=f"del_plan:{product_id}:{plan_id}")],
        [InlineKeyboardButton("⬅️ Back", callback_data=f"admin_prod_plans:{product_id}")]
    ]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="HTML")


async def start_edit_plan_field(query, context, product_id: int, plan_id: int, field: str):
    if not is_admin(query.from_user.id):
        return
    context.user_data["edit_plan_prod_id"] = product_id
    context.user_data["edit_plan_id"] = plan_id
    context.user_data["state"] = f"await_edit_plan_{field}"
    prompts = {
        "name": "🏷️ Send new Plan Name (e.g., <code>1 Day</code>):",
        "price": "💰 Send new Price in ₹ (e.g., <code>250</code>):",
        "hours": "⏱️ Send new API Time in Hours (e.g., <code>24</code>):",
    }
    await query.edit_message_text(
        prompts[field],
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]]),
        parse_mode="HTML"
    )


async def start_add_plan(query, context, product_id: int):
    if not is_admin(query.from_user.id):
        return
    context.user_data["edit_plan_prod_id"] = product_id
    context.user_data["state"] = "await_new_plan"
    await query.edit_message_text(
        "➕ <b>Add New Plan</b>\n\nSend in format:\n<code>Plan Name = Price = Hours</code>\n\n"
        "Example: <code>1 Day = 290 = 24</code>\nExample: <code>7 Days = 999 = 168</code>",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]]),
        parse_mode="HTML"
    )


async def delete_plan_action(query, product_id: int, plan_id: int):
    if not is_admin(query.from_user.id):
        return
    db.delete_plan(plan_id)
    await query.answer("Plan deleted!", show_alert=True)
    await show_admin_product_plans(query, product_id)


async def show_admin_settings(query):
    if not is_admin(query.from_user.id):
        return
    text = (
        f"⚙️ <b>Bot Settings</b>\n\n"
        f"🏷️ Store Name: <b>{STORE_NAME}</b>\n"
        f"💳 UPI ID: <code>{UPI_ID}</code>\n"
        f"📞 Support: <b>{SUPPORT_USERNAME}</b>"
    )
    buttons = [
        [InlineKeyboardButton("🏷️ Edit Store Name", callback_data="edit_setting:store_name")],
        [InlineKeyboardButton("💳 Edit UPI ID", callback_data="edit_setting:upi_id")],
        [InlineKeyboardButton("📞 Edit Support Username", callback_data="edit_setting:support_username")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back:admin")]
    ]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="HTML")


async def start_edit_setting(query, context, key: str):
    if not is_admin(query.from_user.id):
        return
    context.user_data["edit_setting_key"] = key
    context.user_data["state"] = "await_edit_setting"
    labels = {
        "store_name": "new Store Name",
        "upi_id": "new UPI ID",
        "support_username": "new Support Username (e.g. @username)",
    }
    await query.edit_message_text(
        f"⚙️ Send {labels.get(key, key)}:",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]]),
        parse_mode="HTML"
    )


async def start_add_product(query, context):
    if not is_admin(query.from_user.id):
        return

    context.user_data["state"] = "await_prod_name"
    await query.edit_message_text(
        "➕ <b>Add New Product</b>\n\nStep 1/4: Enter Product Name",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ]),
        parse_mode="HTML"
    )


async def delete_product(query, product_id: int):
    if not is_admin(query.from_user.id):
        return

    db.delete_product(product_id)
    await query.answer("Product deleted!", show_alert=True)
    await show_admin_products(query)


async def show_admin_coupons(query):
    if not is_admin(query.from_user.id):
        return

    coupons = db.get_all_coupons()
    text = "🎁 <b>Coupons</b>\n\n"

    for cp in coupons:
        expiry = cp.get("expiry_date") or "No expiry"
        text += f"🏷️ {cp['code']} | {cp['type']} | {format_currency(cp['value'])}\n"
        text += f"   Used: {cp['used_count']}/{cp['usage_limit']} | Exp: {expiry}\n\n"

    buttons = [
        [InlineKeyboardButton("➕ Add Coupon", callback_data="admin_add_coupon")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back:admin")]
    ]

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="HTML"
    )


async def start_add_coupon(query, context):
    if not is_admin(query.from_user.id):
        return

    context.user_data["state"] = "await_coupon_code"
    await query.edit_message_text(
        "🎁 <b>Add Coupon</b>\n\nSend coupon details in format:\n"
        "<code>CODE TYPE VALUE DAYS_LIMIT</code>\n\n"
        "Example: <code>SAVE10 PERCENT 10 30</code>\n"
        "Example: <code>WELCOME FLAT 50 7</code>",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ]),
        parse_mode="HTML"
    )


async def start_broadcast(query, context):
    if not is_admin(query.from_user.id):
        return

    context.user_data["state"] = "await_broadcast"
    await query.edit_message_text(
        "📢 <b>Broadcast Message</b>\n\nSend the message you want to broadcast to all users:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ]),
        parse_mode="HTML"
    )


async def start_admin_add_balance(query, context):
    if not is_admin(query.from_user.id):
        return

    context.user_data["state"] = "await_admin_user_id"
    await query.edit_message_text(
        "➕ <b>Add Balance to User</b>\n\nSend user Telegram ID:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ]),
        parse_mode="HTML"
    )



# ═══════════════════════════════════════════════════════════════════
# MESSAGE HANDLER
# ═══════════════════════════════════════════════════════════════════

async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = db.get_user(user_id)

    if not user:
        db.create_user(user_id, update.effective_user.username, update.effective_user.first_name)
        user = db.get_user(user_id)

    state = context.user_data.get("state")
    text = update.message.text.strip() if update.message.text else ""

    # ─── Amount Input ───
    if state == "await_amount":
        try:
            amount = float(text)
            if amount < 10:
                await update.message.reply_text("❌ Minimum amount is ₹10.")
                return
            await show_payment_details_from_message(update, context, amount)
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid number.")

    # ─── UTR Input ───
    elif state == "await_utr":
        tx_id = context.user_data.get("tx_id")
        amount = context.user_data.get("recharge_amount")

        if not tx_id:
            await update.message.reply_text("❌ Session expired. Start again.")
            return

        db.update_transaction(tx_id, utr=text)
        context.user_data.clear()

        await update.message.reply_text(
            f"✅ <b>Payment Submitted!</b>\n\n"
            f"💰 Amount: {format_currency(amount)}\n"
            f"🔢 UTR: <code>{text}</code>\n\n"
            f"⏳ Your payment will be verified within 10-30 minutes.",
            reply_markup=get_main_menu(user_id),
            parse_mode="HTML"
        )

        await context.bot.send_message(
            chat_id=ADMIN_ID,
            text=f"💳 <b>NEW PAYMENT REQUEST</b>\n\n"
                 f"👤 User: @{user.get('username') or user_id}\n"
                 f"🆔 User ID: <code>{user_id}</code>\n"
                 f"💰 Amount: {format_currency(amount)}\n"
                 f"🔢 UTR: <code>{text}</code>\n\n"
                 f"Check admin panel to approve.",
            parse_mode="HTML"
        )

    # ─── Android ID Input ───
    elif state == "await_android_id":
        pending = context.user_data.get("pending_purchase")
        if not pending:
            await update.message.reply_text("❌ Session expired.")
            return

        android_id = text
        context.user_data.pop("state", None)
        context.user_data.pop("pending_purchase", None)

        product = db.get_product(pending["product_id"])
        plan = db.get_plan(pending["plan_id"])
        balance = float(user["balance"])
        price = float(plan["price"])

        await update.message.reply_text(
            f"📦 <b>ORDER SUMMARY</b>\n\n"
            f"🎮 Product: {product['name']}\n"
            f"📋 Plan: {plan['plan_name']}\n"
            f"📱 Android ID: <code>{android_id}</code>\n"
            f"💰 Price: {format_currency(price)}\n"
            f"💳 Balance After: {format_currency(balance - price)}\n\n"
            f"Do you want to confirm?",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Confirm", callback_data=f"confirm_buy:{pending['product_id']}:{pending['plan_id']}")],
                [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
            ]),
            parse_mode="HTML"
        )
        context.user_data["android_id"] = android_id

    # ─── Coupon Redeem ───
    elif state == "await_coupon":
        context.user_data.pop("state", None)
        coupon = db.get_coupon(text)

        if not coupon:
            await update.message.reply_text(
                "❌ Invalid or expired coupon code.",
                reply_markup=get_main_menu(user_id)
            )
            return

        if coupon["used_count"] >= coupon["usage_limit"]:
            await update.message.reply_text(
                "❌ This coupon has reached its usage limit.",
                reply_markup=get_main_menu(user_id)
            )
            return

        db.use_coupon(text)

        if coupon["type"] == "BALANCE":
            db.update_balance(user_id, float(coupon["value"]))
            await update.message.reply_text(
                f"🎁 <b>Coupon Redeemed!</b>\n\n"
                f"💰 {format_currency(coupon['value'])} added to your wallet!",
                reply_markup=get_main_menu(user_id),
                parse_mode="HTML"
            )
        else:
            await update.message.reply_text(
                f"🎁 Coupon <b>{coupon['code']}</b> redeemed!\n"
                f"Use it during checkout for {coupon['type']} discount.",
                reply_markup=get_main_menu(user_id),
                parse_mode="HTML"
            )

    # ─── Add Product Flow ───
    elif state == "await_prod_name":
        context.user_data["prod_name"] = text
        context.user_data["state"] = "await_prod_group"

        buttons = [
            [InlineKeyboardButton("🎮 Gaming", callback_data="prod_group:🎮 Gaming")],
            [InlineKeyboardButton("💻 Software", callback_data="prod_group:💻 Software")],
            [InlineKeyboardButton("🎁 Gift Cards", callback_data="prod_group:🎁 Gift Cards")],
            [InlineKeyboardButton("📺 Subscriptions", callback_data="prod_group:📺 Subscriptions")],
            [InlineKeyboardButton("🔐 License Keys", callback_data="prod_group:🔐 License Keys")],
            [InlineKeyboardButton("🧩 Other", callback_data="prod_group:🧩 Other")],
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ]
        await update.message.reply_text(
            "Step 2/4: Select Product Group",
            reply_markup=InlineKeyboardMarkup(buttons)
        )

    elif state == "await_prod_plans":
        try:
            plans = []
            for line in text.split("\n"):
                if "=" in line:
                    name, price = line.split("=", 1)
                    plans.append((name.strip(), float(price.strip())))

            if not plans:
                await update.message.reply_text("❌ Invalid format. Use: Plan Name = Price")
                return

            context.user_data["prod_plans"] = plans
            context.user_data["state"] = "await_prod_desc"
            await update.message.reply_text(
                "Step 4/4: Send Product Description (or send '-' to skip):",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
                ])
            )
        except Exception as e:
            await update.message.reply_text(f"❌ Error parsing plans: {e}")

    elif state == "await_prod_desc":
        desc = text if text != "-" else ""
        context.user_data["prod_desc"] = desc

        name = context.user_data["prod_name"]
        group = context.user_data["prod_group"]
        plans = context.user_data["prod_plans"]

        product_id = db.create_product(name, group, desc)
        for plan_name, price in plans:
            api_hours = API_HOURS_MAP.get(plan_name)
            db.add_product_plan(product_id, plan_name, price, api_hours)

        context.user_data.clear()
        await update.message.reply_text(
            f"✅ Product <b>{name}</b> created with {len(plans)} plans!",
            reply_markup=get_main_menu(user_id),
            parse_mode="HTML"
        )

    # ─── Add Coupon ───
    elif state == "await_coupon_code":
        context.user_data.pop("state", None)
        try:
            parts = text.split()
            if len(parts) < 3:
                raise ValueError("Invalid format")

            code = parts[0].upper()
            type_ = parts[1].upper()
            value = float(parts[2])
            days = int(parts[3]) if len(parts) > 3 else 30
            limit = int(parts[4]) if len(parts) > 4 else 1

            db.create_coupon(code, type_, value, days, limit)
            await update.message.reply_text(
                f"✅ Coupon <b>{code}</b> created!",
                reply_markup=get_main_menu(user_id),
                parse_mode="HTML"
            )
        except Exception as e:
            await update.message.reply_text(
                f"❌ Error: {e}\nFormat: CODE TYPE VALUE DAYS LIMIT",
                reply_markup=get_main_menu(user_id)
            )

    # ─── Broadcast ───
    elif state == "await_broadcast":
        context.user_data.pop("state", None)
        users = db.get_all_users(limit=10000)
        sent = 0
        failed = 0

        await update.message.reply_text("📢 Broadcasting... Please wait.")

        for u in users:
            try:
                await context.bot.send_message(
                    chat_id=u["telegram_id"],
                    text=f"📢 <b>Announcement from {STORE_NAME}</b>\n\n{text}",
                    parse_mode="HTML"
                )
                sent += 1
                await asyncio.sleep(0.05)
            except Exception:
                failed += 1

        await update.message.reply_text(
            f"✅ Broadcast complete!\nSent: {sent}\nFailed: {failed}",
            reply_markup=get_main_menu(user_id)
        )

    # ─── Admin Add Balance ───
    elif state == "await_admin_user_id":
        try:
            target_id = int(text)
            context.user_data["target_user_id"] = target_id
            context.user_data["state"] = "await_admin_amount"
            await update.message.reply_text(
                "Enter amount to add:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
                ])
            )
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid numeric User ID.")

    elif state == "await_admin_amount":
        try:
            amount = float(text)
            target_id = context.user_data.get("target_user_id")

            db.update_balance(target_id, amount)
            context.user_data.clear()

            await update.message.reply_text(
                f"✅ Added {format_currency(amount)} to user <code>{target_id}</code>",
                reply_markup=get_main_menu(user_id),
                parse_mode="HTML"
            )

            try:
                await context.bot.send_message(
                    chat_id=target_id,
                    text=f"🎉 <b>Balance Added!</b>\n\n"
                         f"💰 {format_currency(amount)} has been added to your wallet by admin.",
                    parse_mode="HTML"
                )
            except Exception:
                pass
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid amount.")

    # ─── Admin Edit Product / Plan / Settings ───
    elif state == "await_edit_prod_name":
        if not is_admin(user_id):
            return
        prod_id = context.user_data.pop("edit_prod_id", None)
        context.user_data.pop("state", None)
        db.update_product(prod_id, name=text)
        await update.message.reply_text(
            f"✅ Product name updated to <b>{text}</b>.",
            reply_markup=get_admin_keyboard(),
            parse_mode="HTML"
        )

    elif state == "await_edit_prod_desc":
        if not is_admin(user_id):
            return
        prod_id = context.user_data.pop("edit_prod_id", None)
        context.user_data.pop("state", None)
        desc = "" if text == "-" else text
        db.update_product(prod_id, description=desc)
        await update.message.reply_text(
            "✅ Product description updated.",
            reply_markup=get_admin_keyboard(),
            parse_mode="HTML"
        )

    elif state == "await_edit_plan_name":
        if not is_admin(user_id):
            return
        plan_id = context.user_data.pop("edit_plan_id", None)
        context.user_data.pop("edit_plan_prod_id", None)
        context.user_data.pop("state", None)
        db.update_plan(plan_id, plan_name=text)
        await update.message.reply_text(
            f"✅ Plan name updated to <b>{text}</b>.",
            reply_markup=get_admin_keyboard(),
            parse_mode="HTML"
        )

    elif state == "await_edit_plan_price":
        if not is_admin(user_id):
            return
        try:
            price = float(text)
            plan_id = context.user_data.pop("edit_plan_id", None)
            context.user_data.pop("edit_plan_prod_id", None)
            context.user_data.pop("state", None)
            db.update_plan(plan_id, price=price)
            await update.message.reply_text(
                f"✅ Plan price updated to <b>{format_currency(price)}</b>.",
                reply_markup=get_admin_keyboard(),
                parse_mode="HTML"
            )
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid numeric price.")

    elif state == "await_edit_plan_hours":
        if not is_admin(user_id):
            return
        try:
            hours = int(text)
            plan_id = context.user_data.pop("edit_plan_id", None)
            context.user_data.pop("edit_plan_prod_id", None)
            context.user_data.pop("state", None)
            db.update_plan(plan_id, api_hours=hours)
            await update.message.reply_text(
                f"✅ Plan time updated to <b>{hours} hours</b>.",
                reply_markup=get_admin_keyboard(),
                parse_mode="HTML"
            )
        except ValueError:
            await update.message.reply_text("❌ Please enter a valid integer for hours.")

    elif state == "await_new_plan":
        if not is_admin(user_id):
            return
        try:
            parts = [p.strip() for p in text.split("=")]
            if len(parts) < 2:
                raise ValueError("Invalid format")
            plan_name = parts[0]
            price = float(parts[1])
            hours = int(parts[2]) if len(parts) > 2 else API_HOURS_MAP.get(plan_name)
            prod_id = context.user_data.pop("edit_plan_prod_id", None)
            context.user_data.pop("state", None)
            db.add_product_plan(prod_id, plan_name, price, hours)
            await update.message.reply_text(
                f"✅ Plan <b>{plan_name}</b> ({format_currency(price)}, {hours or 0}h) added!",
                reply_markup=get_admin_keyboard(),
                parse_mode="HTML"
            )
        except Exception:
            await update.message.reply_text("❌ Invalid format. Use: <code>Plan Name = Price = Hours</code>", parse_mode="HTML")

    elif state == "await_edit_setting":
        if not is_admin(user_id):
            return
        key = context.user_data.pop("edit_setting_key", None)
        context.user_data.pop("state", None)
        if key:
            db.set_setting(key, text)
            load_settings_from_db()
        await update.message.reply_text(
            f"✅ Setting <b>{key}</b> updated to <code>{text}</code>.",
            reply_markup=get_admin_keyboard(),
            parse_mode="HTML"
        )

    else:
        await update.message.reply_text(
            "👋 Welcome! Use the menu below:",
            reply_markup=get_main_menu(user_id)
        )


async def show_payment_details_from_message(update, context, amount: float):
    context.user_data["recharge_amount"] = amount
    context.user_data["state"] = "await_screenshot"

    qr_bio = generate_upi_qr(amount)

    text = f"""💳 <b>Payment Details</b>

Amount: {format_currency(amount)}
UPI ID: <code>{UPI_ID}</code>

✅ Steps:
1. Scan QR or pay to UPI ID
2. Save screenshot
3. Upload screenshot here
4. Enter UTR Number

⏳ Payment will be approved within 10-30 minutes."""

    await update.message.reply_photo(
        photo=InputFile(qr_bio, filename="payment_qr.png"),
        caption=text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ]),
        parse_mode="HTML"
    )


# ═══════════════════════════════════════════════════════════════════
# PHOTO HANDLER (Screenshot Upload)
# ═══════════════════════════════════════════════════════════════════

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    state = context.user_data.get("state")

    if state != "await_screenshot":
        await update.message.reply_text("❌ I wasn't expecting a photo. Please use the menu.")
        return

    amount = context.user_data.get("recharge_amount", 0)
    photo_file = update.message.photo[-1]
    file_id = photo_file.file_id

    user = db.get_user(user_id)
    tx_id = db.create_transaction(user["id"], amount)
    db.update_transaction(tx_id, screenshot=file_id)

    context.user_data["tx_id"] = tx_id
    context.user_data["state"] = "await_utr"

    await update.message.reply_text(
        "✅ Screenshot received!\n\n"
        "Step 2/2: Please enter the UTR/Transaction Reference Number:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Cancel", callback_data="cancel_action")]
        ])
    )


class HealthCheckHandler(BaseHTTPRequestHandler):
    """Lightweight HTTP handler for Render port binding and UptimeRobot pings."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"OK - Bot is running")

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()

    def log_message(self, format, *args):
        # Suppress per-ping access logs so Render logs stay clean
        return


def start_keep_alive_server():
    port = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthCheckHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info(f"🌐 Keep-alive HTTP server listening on port {port}")


# ═══════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════

def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is not set!")

    start_keep_alive_server()

    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("admin", admin_command))

    application.add_handler(CallbackQueryHandler(callback_handler))

    application.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))

    logger.info(f"🚀 {STORE_NAME} Bot started!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
