# Copyright © Sabarna Barik 
# 
# This code is open-source for **educational and non-commercial purposes only**.
# 
# You may:
# - Read, study, and learn from this code.
# - Modify or experiment with it for personal learning.
# 
# You may NOT:
# - Claim this code as your own.
# - Use this code in commercial projects or for profit without written permission.
# - Distribute this code as your own work.
# 
# If you use or adapt this code, you **must give credit** to the original author: Sabarna Barik
# For commercial use or special permissions, contact: sabarnabarik@gmail.com
# 
# # Copyright © 2026 Sabarna Barik
# # Non-commercial use only. Credit required if used.
# 
# License:
# This project is open-source for learning only.
# Commercial use is prohibited.
# Credit is required if you use any part of this code.

import os, json, random, string, base64, io, re, time
from functools import wraps
from datetime import datetime, timedelta, timezone

def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)
import requests, qrcode, cloudinary, cloudinary.uploader
from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash, jsonify)
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
from supabase import create_client, Client
from rapidfuzz import fuzz
from gmail_auth import send_gmail

# APScheduler for auto-expiry of uncollected borrows (TASK-2/3)
try:
    from apscheduler.schedulers.background import BackgroundScheduler
    _SCHEDULER_AVAILABLE = True
except ImportError:
    _SCHEDULER_AVAILABLE = False

load_dotenv()

app = Flask(__name__)
# Security Fix (TASK-5): Avoid hardcoded fallback secret key
_secret = os.getenv("SECRET_KEY")
if not _secret:
    import secrets
    print("WARNING: No SECRET_KEY found in environment. Generating a secure random key for this session.")
    _secret = secrets.token_hex(32)
app.secret_key = _secret
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=365)
app.config['SESSION_PERMANENT'] = True
import re
def prune_css_file():
    try:
        css_path = 'static/css/style.css'
        if not os.path.exists(css_path):
            return
        with open(css_path, 'r') as f:
            content = f.read()
        
        sections_to_remove = [
            "Admin Stats",
            "Quick Actions",
            "Admin Counter Search",
            "Promote",
            "Analytics & Tables",
            "Charts",
            "Dashboard",
            "Tables"
        ]
        
        for section in sections_to_remove:
            pattern = r"/\* ---------- " + re.escape(section) + r" ---------- \*/.*?((?=/\* ---------- )|\Z)"
            content = re.sub(pattern, "", content, flags=re.DOTALL)
            
        with open(css_path, 'w') as f:
            f.write(content)
        print("[System] CSS Pruning complete.")
    except Exception as e:
        print(f"[System] CSS Pruning error: {e}")

if not os.environ.get('WERKZEUG_RUN_MAIN'):
    prune_css_file()
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

from typing import cast

if not SUPABASE_URL or not SUPABASE_KEY:
    print("CRITICAL: Supabase credentials are missing! The application will not function.")
    supabase = cast(Client, None)
else:
    try:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        print(f"CRITICAL: Failed to initialize Supabase: {e}")
        supabase = cast(Client, None)
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME", ""),
    api_key=os.getenv("CLOUDINARY_API_KEY", ""),
    api_secret=os.getenv("CLOUDINARY_API_SECRET", ""),
    secure=True
)

MAX_BOOKS_STUDENT = 3
MAX_BOOKS_TEACHER = 5
FINE_PER_DAY = 5
BORROW_DAYS  = 30
COLLECTION_DEADLINE_MINUTES = 10   # minutes student has to collect book after borrow request
APP_NAME     = "MyLibrary"

def upload_to_cloudinary(file_storage, folder="mylibrary", public_id=None):
    if not file_storage or not file_storage.filename:
        return None
    try:
        file_storage.stream.seek(0)
        file_bytes = file_storage.stream.read()
        if not file_bytes:
            print("Cloudinary: empty file")
            return None
        opts = {'folder': folder, 'resource_type': 'image', 'quality': 'auto:good', 'fetch_format': 'auto'}
        if public_id:
            opts['public_id'] = public_id
        result = cloudinary.uploader.upload(file_bytes, **opts)
        url = result.get('secure_url')
        print(f"Cloudinary upload success: {url}")
        return url
    except Exception as e:
        print(f"Cloudinary upload error: {e}")
        return None

@app.route('/api/upload', methods=['POST'])
def api_upload():
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    folder = request.form.get('folder', 'mylibrary/others')
    url = upload_to_cloudinary(file, folder=folder)
    
    if url:
        return jsonify({'url': url})
    return jsonify({'error': 'Upload failed'}), 500

def generate_otp(length=6):
    return ''.join(random.choices(string.digits, k=length))

def generate_token(prefix='BORROW', length=8):
    return f"{prefix}-{''.join(random.choices(string.ascii_uppercase+string.digits, k=length))}"

def generate_qr_base64(data):
    from qrcode.image.pil import PilImage
    qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=8, border=2)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(image_factory=PilImage, fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return base64.b64encode(buf.read()).decode('utf-8')

def send_email(to_email, subject, body):
    return send_gmail(to_email, subject, body)

def calculate_fine(due_date_str, return_date=None):
    if not due_date_str:
        return 0
    try:
        if isinstance(due_date_str, str):
            due = datetime.fromisoformat(due_date_str.replace('Z', '+00:00')).replace(tzinfo=None)
        else:
            due = due_date_str
        check = return_date if return_date else utcnow()
        if isinstance(check, str):
            check = datetime.fromisoformat(check.replace('Z', '+00:00')).replace(tzinfo=None)
        return max(0, (check - due).days * FINE_PER_DAY) if check > due else 0
    except:
        return 0

def get_user_borrow_count(user_id):
    try:
        r = supabase.table('borrows').select('id', count='exact').eq('user_id', user_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute()  # type: ignore
        return r.count or 0
    except:
        return 0

def fuzzy_search_books(query, books):
    if not query or not books:
        return books
    scored = []
    for b in books:
        s = max(
            fuzz.partial_ratio(query.lower(), (b.get('title') or '').lower()),
            fuzz.partial_ratio(query.lower(), (b.get('author') or '').lower()),
            fuzz.partial_ratio(query.lower(), (b.get('trade') or '').lower()),
            fuzz.partial_ratio(query.lower(), (b.get('semester') or '').lower()),
        )
        if s >= 40:
            scored.append((b, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    return [i[0] for i in scored]

def fmt_date(dt_str):
    if not dt_str:
        return ''
    try:
        dt = datetime.fromisoformat(str(dt_str).replace('Z', '+00:00')).replace(tzinfo=None)
        return dt.strftime('%d %b %Y')
    except Exception as e:
        print(f"[WARNING] fmt_date failed to parse '{dt_str}': {e}")
        return str(dt_str)

app.jinja_env.globals['fmt_date']        = fmt_date  # type: ignore
app.jinja_env.globals['calculate_fine'] = calculate_fine  # type: ignore
app.jinja_env.globals['APP_NAME']       = APP_NAME  # type: ignore

# Simple in-memory cache for search endpoints (local performance)
_search_cache = {}
_search_cache_ttl = 20  # seconds

def _cache_get(key):
    item = _search_cache.get(key)
    if not item:
        return None
    ts, val = item
    if time.time() - ts > _search_cache_ttl:
        _search_cache.pop(key, None)
        return None
    return val

def _cache_set(key, val):
    _search_cache[key] = (time.time(), val)

# ═══ PREMIUM EMAIL TEMPLATES ═══
from email_templates import (
    email_otp, email_borrow_approved, email_return_success,
    email_admin_approval, email_overdue, email_reservation_ready,
    email_account_rejected, email_deletion_prevented, email_reservation_expired
)

def login_required(f):
    @wraps(f)
    def d(*a, **k):
        if 'user_id' not in session:
            if request.is_json:
                return jsonify({'error': 'Session expired. Please log in again.'}), 401
            flash('Please login to continue.', 'warning')
            return redirect(url_for('login'))
        return f(*a, **k)
    return d

def admin_required(f):
    @wraps(f)
    def d(*a, **k):
        if 'user_id' not in session:
            if request.is_json:
                return jsonify({'error': 'Session expired. Please log in again.'}), 401
            return redirect(url_for('login'))
        if session.get('role') != 'admin':
            if request.is_json:
                return jsonify({'error': 'Admin access required.'}), 403
            flash('Admin access required.', 'danger')
            return redirect(url_for('index'))
        return f(*a, **k)
    return d

def approved_required(f):
    @wraps(f)
    def d(*a, **k):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        if not session.get('is_approved') and session.get('role') != 'admin':
            return redirect(url_for('pending'))
        return f(*a, **k)
    return d

@app.context_processor
def inject_globals():
    user = None
    max_books = MAX_BOOKS_STUDENT
    if 'user_id' in session:
        try:
            r = supabase.table('users').select('*').eq('id', session['user_id']).execute()
            if r.data:
                user = r.data[0]
                if user.get('user_type') == 'teacher':
                    max_books = MAX_BOOKS_TEACHER
        except:
            pass
    return dict(current_user=user, max_books=max_books, fine_per_day=FINE_PER_DAY, app_name=APP_NAME)

# ═══ AUTH ROUTES ═══

@app.route('/')
def home():
    if 'user_id' in session:
        return redirect(url_for('admin_dashboard') if session.get('role') == 'admin' else url_for('index'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name         = request.form.get('name', '').strip()
        email        = request.form.get('email', '').strip().lower()
        password     = request.form.get('password', '')
        confirm      = request.form.get('confirm_password', '')
        user_type    = request.form.get('user_type', '')
        year         = request.form.get('year', '')
        trade        = request.form.get('trade', '').strip()
        reg_number   = request.form.get('reg_number', '').strip()
        profile_image_url = request.form.get('profile_image_url', '').strip()
        errors = []
        if len(name) < 2:                                           errors.append('Name must be at least 2 characters.')
        if '@' not in email:                                        errors.append('Valid email required.')
        if len(password) < 8:                                       errors.append('Password: min 8 characters.')
        if not re.search(r'[A-Z]', password):                      errors.append('Password: need uppercase.')
        if not re.search(r'\d', password):                        errors.append('Password: need a number.')
        if not re.search(r'[!@#$%^&*(),.?":{}|<>_\-]', password): errors.append('Password: need special char.')
        if password != confirm:                                     errors.append('Passwords do not match.')
        if user_type not in ['student', 'teacher']:                 errors.append('Select Student or Teacher.')
        if user_type == 'student' and not year:                     errors.append('Select your year.')
        if not trade:                                               errors.append('Select or enter your trade.')
        if user_type == 'student' and not reg_number:               errors.append('Registration number required.')
        if not profile_image_url:                                   errors.append('Profile photo is required. Please upload a photo.')
        elif not profile_image_url.startswith('https://res.cloudinary.com/'): errors.append('Invalid image source. Please upload via the provided interface.')
        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('register.html', form_data=request.form)
        try:
            if supabase.table('users').select('id').eq('email', email).execute().data:
                flash('Email already registered.', 'danger')
                return render_template('register.html', form_data=request.form)
            # profile_image_url already set from hidden form field (browser uploaded directly)
            otp     = generate_otp()
            expires = (utcnow() + timedelta(minutes=10)).isoformat() + 'Z'
            supabase.table('otp_store').delete().eq('email', email).eq('purpose', 'register').execute()
            supabase.table('otp_store').insert({'email': email, 'otp': otp, 'purpose': 'register', 'expires_at': expires}).execute()
            session['reg_data'] = {
                'name': name, 'email': email,
                'password_hash': generate_password_hash(password),
                'user_type': user_type,
                'year': year if user_type == 'student' else None,
                'trade': trade,
                'reg_number': reg_number if user_type == 'student' else None,
                'profile_image_url': profile_image_url
            }
            send_email(email, f'{APP_NAME} — OTP Verification', email_otp(otp, 'register'))
            flash(f'OTP sent to {email}.', 'success')
            return redirect(url_for('verify_otp', email=email, purpose='register'))
        except Exception as e:
            flash(f'Error: {e}', 'danger')
    return render_template('register.html', form_data={})

@app.route('/verify-otp/<email>/<purpose>', methods=['GET', 'POST'])
def verify_otp(email, purpose):
    if request.method == 'POST':
        entered = request.form.get('otp', '').strip()
        try:
            rec_r = supabase.table('otp_store').select('*').eq('email', email).eq('purpose', purpose).order('created_at', desc=True).limit(1).execute()
            if not rec_r.data:
                flash('OTP not found.', 'danger')
                return render_template('verify_otp.html', email=email, purpose=purpose)
            rec = rec_r.data[0]
            exp = datetime.fromisoformat(rec['expires_at'].replace('Z', '+00:00')).replace(tzinfo=None)
            if utcnow() > exp:
                supabase.table('otp_store').delete().eq('id', rec['id']).execute()
                flash('OTP expired.', 'danger')
                return redirect(url_for('register') if purpose == 'register' else url_for('forgot_password'))
            if rec['otp'] != entered:
                flash('Invalid OTP.', 'danger')
                return render_template('verify_otp.html', email=email, purpose=purpose)
            supabase.table('otp_store').delete().eq('id', rec['id']).execute()
            if purpose == 'register':
                rd = session.get('reg_data')
                if not rd:
                    flash('Session expired.', 'danger')
                    return redirect(url_for('register'))
                supabase.table('users').insert({
                    'name': rd['name'], 'email': rd['email'], 'password_hash': rd['password_hash'],
                    'role': 'user', 'user_type': rd['user_type'], 'year': rd.get('year'),
                    'trade': rd.get('trade'), 'reg_number': rd.get('reg_number'),
                    'profile_image_url': rd.get('profile_image_url'),
                    'is_verified': True, 'is_approved': False, 'is_active': True
                }).execute()
                session.pop('reg_data', None)
                flash('Registration successful! Awaiting admin approval.', 'success')
                return redirect(url_for('login'))
            elif purpose == 'forgot_password':
                session['reset_email'] = email
                session['reset_verified'] = True
                return redirect(url_for('reset_password'))
        except Exception as e:
            flash(f'Error: {e}', 'danger')
    return render_template('verify_otp.html', email=email, purpose=purpose)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('home'))
    if request.method == 'POST':
        email    = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        try:
            r = supabase.table('users').select('*').eq('email', email).execute()
            if not r.data or not check_password_hash(r.data[0]['password_hash'], password):
                flash('Invalid email or password.', 'danger')
                return render_template('login.html')
            u = r.data[0]
            if not u.get('is_verified'):
                flash('Please verify your email first.', 'warning')
                return render_template('login.html')
            if not u.get('is_approved') and u.get('role') != 'admin':
                flash('Account pending admin approval.', 'warning')
                return render_template('login.html')
            if not u.get('is_active', True):
                flash('Account deactivated.', 'danger')
                return render_template('login.html')
            session.permanent = True
            session.update({'user_id': u['id'], 'name': u['name'], 'email': u['email'], 'role': u['role'], 'is_approved': u.get('is_approved', False)})
            flash(f'Welcome back, {u["name"]}! 👋', 'success')
            return redirect(url_for('admin_dashboard') if u['role'] == 'admin' else url_for('index'))
        except Exception as e:
            flash(f'Login error: {e}', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out.', 'info')
    return redirect(url_for('login'))

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        try:
            otp = generate_otp()
            exp = (utcnow() + timedelta(minutes=10)).isoformat() + 'Z'
            supabase.table('otp_store').delete().eq('email', email).eq('purpose', 'forgot_password').execute()
            supabase.table('otp_store').insert({'email': email, 'otp': otp, 'purpose': 'forgot_password', 'expires_at': exp}).execute()
            if supabase.table('users').select('id').eq('email', email).execute().data:
                send_email(email, f'{APP_NAME} — Password Reset OTP', email_otp(otp, 'forgot_password'))
            flash('If that email exists, an OTP has been sent.', 'info')
            return redirect(url_for('verify_otp', email=email, purpose='forgot_password'))
        except Exception as e:
            flash(f'Error: {e}', 'danger')
    return render_template('forgot_password.html')

@app.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    if not session.get('reset_verified') or not session.get('reset_email'):
        flash('Invalid reset session.', 'danger')
        return redirect(url_for('forgot_password'))
    if request.method == 'POST':
        pw = request.form.get('password', '')
        cf = request.form.get('confirm_password', '')
        errs = []
        if len(pw) < 8:                                          errs.append('Min 8 chars.')
        if not re.search(r'[A-Z]', pw):                        errs.append('Need uppercase.')
        if not re.search(r'\d', pw):                          errs.append('Need number.')
        if not re.search(r'[!@#$%^&*(),.?":{}|<>_\-]', pw):  errs.append('Need special char.')
        if pw != cf:                                            errs.append('Passwords do not match.')
        if errs:
            for e in errs:
                flash(e, 'danger')
            return render_template('reset_password.html')
        supabase.table('users').update({'password_hash': generate_password_hash(pw)}).eq('email', session['reset_email']).execute()
        session.pop('reset_email', None)
        session.pop('reset_verified', None)
        flash('Password reset! Please login.', 'success')
        return redirect(url_for('login'))
    return render_template('reset_password.html')

@app.route('/pending')
@login_required
def pending():
    return render_template('pending.html')

# ═══ USER ROUTES ═══

@app.route('/dashboard')
@login_required
@approved_required
def index():
    uid = session['user_id']
    try:
        ab_r = supabase.table('borrows').select('*').eq('user_id', uid).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute()
        active = ab_r.data or []
        overdue_count = sum(1 for b in active if b.get('status') == 'issued' and calculate_fine(b.get('due_date')) > 0)
        book_ids = list(set([b['book_id'] for b in active if b.get('book_id')]))
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, author, cover_url').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}

        for b in active:
            b['book'] = books_map.get(b['book_id'], {})
        recent = supabase.table('books').select('*').order('created_at', desc=True).limit(3).execute().data or []
        return render_template('index.html', active_borrows=active, recent_books=recent, overdue_count=overdue_count, borrow_count=len(active))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('index.html', active_borrows=[], recent_books=[], overdue_count=0, borrow_count=0)

@app.route('/books')
@login_required
@approved_required
def books():
    page = max(1, int(request.args.get('page', 1)))
    per_page = 12
    offset = (page - 1) * per_page
    search = request.args.get('q', '').strip()
    trade_f = request.args.get('trade', '')
    semester = request.args.get('semester', '')
    try:
        q_safe = search.replace(',', ' ').strip()
        q_like = f'%{q_safe}%'
        q = supabase.table('books').select('*', count='exact')  # type: ignore
        if trade_f: q = q.ilike('trade', f'%{trade_f}%')
        if semester: q = q.eq('semester', semester)
        if q_safe:
            q = q.or_(f'title.ilike.{q_like},author.ilike.{q_like},trade.ilike.{q_like}')
        r = q.order('title').range(offset, offset + per_page - 1).execute()
        books_data = r.data or []
        total = r.count or 0
        total_pages = max(1, (total + per_page - 1) // per_page)
        return render_template('books.html', books=books_data, page=page, total_pages=total_pages, total=total, search=search, trade=trade_f, semester=semester, per_page=per_page)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('books.html', books=[], page=1, total_pages=1, total=0, search=search, trade='', semester='', per_page=per_page)

@app.route('/book/<book_id>')
@login_required
@approved_required
def book_detail(book_id):
    try:
        r = supabase.table('books').select('*').eq('id', book_id).execute()
        if not r.data:
            flash('Book not found.', 'danger')
            return redirect(url_for('books'))
        book = r.data[0]
        uid = session['user_id']
        existing = supabase.table('borrows').select('id').eq('user_id', uid).eq('book_id', book_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute()
        in_queue = supabase.table('reservations').select('id').eq('user_id', uid).eq('book_id', book_id).eq('status', 'waiting').execute()
        return render_template('book_detail.html', book=book, already_borrowed=bool(existing.data), in_queue=bool(in_queue.data), borrow_count=get_user_borrow_count(uid))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('books'))

@app.route('/borrow/<book_id>', methods=['POST'])
@login_required
@approved_required
def borrow_book(book_id):
    uid = session['user_id']
    try:
        user_data = supabase.table('users').select('user_type').eq('id', uid).execute().data[0]
        max_limit = MAX_BOOKS_TEACHER if user_data.get('user_type') == 'teacher' else MAX_BOOKS_STUDENT

        if get_user_borrow_count(uid) >= max_limit:
            flash(f'Max borrow limit ({max_limit}) reached.', 'danger')
            return redirect(url_for('book_detail', book_id=book_id))
        bk = supabase.table('books').select('*').eq('id', book_id).execute()
        if not bk.data:
            flash('Book not found.', 'danger')
            return redirect(url_for('books'))
        book = bk.data[0]
        if supabase.table('borrows').select('id').eq('user_id', uid).eq('book_id', book_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute().data:
            flash('Already borrowed or requested.', 'warning')
            return redirect(url_for('book_detail', book_id=book_id))
        if book['available_quantity'] <= 0:
            if supabase.table('reservations').select('id').eq('user_id', uid).eq('book_id', book_id).eq('status', 'waiting').execute().data:
                flash('Already in queue.', 'info')
            else:
                pos = (supabase.table('reservations').select('id', count='exact').eq('book_id', book_id).eq('status', 'waiting').execute().count or 0) + 1  # type: ignore
                supabase.table('reservations').insert({'user_id': uid, 'book_id': book_id, 'position': pos, 'status': 'waiting'}).execute()
                flash(f'Added to queue at position {pos}.', 'info')
            return redirect(url_for('book_detail', book_id=book_id))
        token = generate_token('BORROW')
        collection_deadline = (utcnow() + timedelta(minutes=COLLECTION_DEADLINE_MINUTES)).isoformat() + 'Z'
        br = supabase.table('borrows').insert({
            'user_id': uid, 'book_id': book_id, 'token': token,
            'status': 'approved_pending_issue',
            'issued_type': 'digital',
            'collection_deadline': collection_deadline,
            'qr_scanned': False,
            'created_at': utcnow().isoformat() + 'Z'
        }).execute()
        borrow_id = br.data[0]['id']
        
        # Optimistic Locking (Resolving Audit Finding #5)
        stock_update = supabase.table('books').update({
            'available_quantity': max(0, book['available_quantity'] - 1)
        }).eq('id', book_id).eq('available_quantity', book['available_quantity']).execute()
        
        if not stock_update.data:
            # The stock changed between the read and write (Race Condition caught!)
            # Rollback the borrow record
            supabase.table('borrows').delete().eq('id', borrow_id).execute()
            flash('Sorry, another user just borrowed this book. Please refresh the page.', 'danger')
            return redirect(url_for('book_detail', book_id=book_id))
            
        ur = supabase.table('users').select('name', 'email').eq('id', uid).execute().data[0]
        due = (utcnow() + timedelta(days=BORROW_DAYS)).strftime('%d %B %Y')
        try:
            send_email(ur['email'], f'Borrow Approved: {book["title"]}', email_borrow_approved(ur['name'], book['title'], token, due))
        except Exception as mail_err:
            print(f"[WARN] Email send failed (borrow approved): {mail_err}")
        flash('Borrow approved! Show QR at the library counter.', 'success')
        return redirect(url_for('borrow_qr', borrow_id=borrow_id))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('book_detail', book_id=book_id))

@app.route('/borrow-qr/<borrow_id>')
@login_required
def borrow_qr(borrow_id):
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).eq('user_id', session['user_id']).execute()
        if not r.data:
            flash('Not found.', 'danger')
            return redirect(url_for('my_borrows'))
        b = r.data[0]
        bk = supabase.table('books').select('title', 'author', 'cover_url').eq('id', b['book_id']).execute()
        u = supabase.table('users').select('*').eq('id', session['user_id']).execute()
        user_data = u.data[0] if u.data else {}
        qr_url = request.host_url.rstrip('/') + url_for('admin_process_token', token=b['token'])
        return render_template('borrow_qr.html', borrow=b, book=bk.data[0] if bk.data else {}, qr_data=generate_qr_base64(qr_url), user=user_data)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('my_borrows'))

@app.route('/my-borrows')
@login_required
@approved_required
def my_borrows():
    uid = session['user_id']
    try:
        br_data = supabase.table('borrows').select('*').eq('user_id', uid).order('created_at', desc=True).execute().data or []
        qr_data = supabase.table('reservations').select('*').eq('user_id', uid).in_('status', ['waiting', 'notified']).execute().data or []
        
        book_ids = list(set([b['book_id'] for b in br_data] + [q['book_id'] for q in qr_data]))
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, author, cover_url').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}

        borrows = []
        for b in br_data:
            b['book'] = books_map.get(b['book_id'], {})
            b['current_fine'] = calculate_fine(b.get('due_date')) if b.get('status') == 'issued' else (b.get('fine') or 0)
            borrows.append(b)
            
        queues = []
        for q in qr_data:
            q['book'] = books_map.get(q['book_id'], {})
            queues.append(q)
            
        return render_template('my_borrows.html', borrows=borrows, queue_items=queues)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('my_borrows.html', borrows=[], queue_items=[])

@app.route('/return-request/<borrow_id>', methods=['POST'])
@login_required
def return_request(borrow_id):
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).eq('user_id', session['user_id']).execute()
        if not r.data or r.data[0]['status'] != 'issued':
            flash('Cannot process return.', 'warning')
            return redirect(url_for('my_borrows'))
        rt = generate_token('RETURN')
        supabase.table('borrows').update({'status': 'return_pending', 'return_token': rt, 'collection_deadline': (utcnow() + timedelta(minutes=15)).isoformat() + 'Z'}).eq('id', borrow_id).execute()
        return redirect(url_for('return_qr', borrow_id=borrow_id))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('my_borrows'))
@app.route('/cancel-reservation/<reservation_id>', methods=['POST'])
@login_required
def cancel_reservation(reservation_id):
    try:
        r = supabase.table('reservations').select('*').eq('id', reservation_id).eq('user_id', session['user_id']).execute()
        if not r.data:
            flash('Reservation not found.', 'danger')
            return redirect(url_for('my_borrows'))
        supabase.table('reservations').update({'status': 'cancelled'}).eq('id', reservation_id).execute()
        flash('Reservation cancelled successfully.', 'success')
        return redirect(url_for('my_borrows'))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('my_borrows'))

@app.route('/cancel-return/<borrow_id>', methods=['POST'])
@login_required
def cancel_return(borrow_id):
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).eq('user_id', session['user_id']).execute()
        if not r.data or r.data[0]['status'] != 'return_pending':
            flash('Cannot cancel this request.', 'danger')
            return redirect(url_for('my_borrows'))
        supabase.table('borrows').update({'status': 'issued', 'return_token': None, 'collection_deadline': None}).eq('id', borrow_id).execute()
        flash('Return request cancelled.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('my_borrows'))
@app.route('/return-qr/<borrow_id>')
@login_required
def return_qr(borrow_id):
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).eq('user_id', session['user_id']).execute()
        if not r.data:
            flash('Not found.', 'danger')
            return redirect(url_for('my_borrows'))
        b = r.data[0]
        bk = supabase.table('books').select('title', 'author', 'cover_url').eq('id', b['book_id']).execute()
        u = supabase.table('users').select('*').eq('id', session['user_id']).execute()
        user_data = u.data[0] if u.data else {}
        qr_url = request.host_url.rstrip('/') + url_for('admin_process_token', token=b.get('return_token', ''))
        return render_template('return_qr.html', borrow=b, book=bk.data[0] if bk.data else {}, qr_data=generate_qr_base64(qr_url), current_fine=calculate_fine(b.get('due_date')), user=user_data)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('my_borrows'))

@app.route('/library-card')
@login_required
@approved_required
def library_card():
    return redirect(url_for('user_profile'))

@app.route('/profile')
@login_required
@approved_required
def user_profile():
    uid = session['user_id']
    try:
        ur = supabase.table('users').select('*').eq('id', uid).execute()
        if not ur.data:
            return redirect(url_for('login'))
        user = ur.data[0]
        borrow_count = get_user_borrow_count(uid)
        total_borrows = supabase.table('borrows').select('id', count='exact').eq('user_id', uid).execute().count or 0  # type: ignore
        fines_paid = sum((b.get('fine') or 0) for b in (supabase.table('borrows').select('fine').eq('user_id', uid).eq('status', 'returned').execute().data or []))
        
        # Library Card Data
        br_data = supabase.table('borrows').select('*').eq('user_id', uid).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute().data or []
        qr_data = supabase.table('reservations').select('*').eq('user_id', uid).eq('status', 'waiting').execute()
        
        book_ids = list(set(b['book_id'] for b in br_data if b.get('book_id')))
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, author').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}
        
        card_qr_url = request.host_url.rstrip('/') + url_for('admin_process_token', token=f'LIBCARD-{uid}')
        card_qr = generate_qr_base64(card_qr_url)
        enriched_borrows = []
        for b in br_data:
            b['book'] = books_map.get(b['book_id'], {})
            enriched_borrows.append(b)

        return render_template('profile.html', user=user, borrow_count=borrow_count, total_borrows=total_borrows, fines_paid=fines_paid, borrows=enriched_borrows, queues=qr_data.data or [], card_qr=card_qr)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('index'))

@app.route('/profile/update', methods=['POST'])
@login_required
@approved_required
def update_profile():
    uid = session['user_id']
    try:
        trade = request.form.get('trade', '').strip()
        profile_image_url = request.form.get('profile_image_url', '').strip()
        
        errors = []
        if profile_image_url and not profile_image_url.startswith('https://res.cloudinary.com/'):
            errors.append('Invalid image source. Please use the upload button.')
        
        if errors:
            for e in errors:
                flash(e, 'danger')
            return redirect(url_for('user_profile'))
        
        update_data = {}
        if trade: update_data['trade'] = trade
        if profile_image_url: update_data['profile_image_url'] = profile_image_url
        
        if update_data:
            supabase.table('users').update(update_data).eq('id', uid).execute()
        flash('Profile updated successfully!', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('user_profile'))


@app.route('/helpdesk')
@login_required
@approved_required
def helpdesk():
    return render_template('helpdesk.html')

@app.route('/api/helpdesk', methods=['POST'])
@login_required
def helpdesk_api():
    data    = request.json or {}
    message = data.get('message', '').strip()
    if not message:
        return jsonify({'error': 'Empty'}), 400
    msg = message.lower()
    
    user_type = 'student'
    if 'user_id' in session:
        try:
            ud = supabase.table('users').select('user_type').eq('id', session['user_id']).execute().data[0]
            user_type = ud.get('user_type', 'student')
        except: pass
    max_b = MAX_BOOKS_TEACHER if user_type == 'teacher' else MAX_BOOKS_STUDENT

    responses = [
        (['hello','hi','hey','hii','helo','namaste','good morning','good afternoon','good evening'], f"Hello! Welcome to {APP_NAME} helpdesk.\n\nI can help you with:\n• How to borrow or return books\n• Fine and due date queries\n• Queue and reservation system\n• Registration and account help\n• Library rules and timings\n• Searching for books\n\nWhat do you need help with?"),
        (['how to borrow','borrow a book','borrow kaise','how do i borrow','borrow book','want to borrow','kitab kaise lu'], f"To borrow a book:\n1. Go to the Books page\n2. Click on any book\n3. Click Borrow Now\n4. A QR code and token is generated\n5. Go to the library counter\n6. Show your QR code to the librarian\n7. They scan it and hand you the book\n\nYou can borrow up to {max_b} books at a time."),
        (['borrow limit','how many books','maximum books','max books','kitne books','kitni kitabein'], f"You can borrow a maximum of {max_b} books at one time.\n\nYou must return at least one book before borrowing more once you reach the limit.\n\nCheck your current count in My Borrows."),
        (['how to return','return a book','return kaise','book return','return krna','want to return','kitab wapas'], "To return a book:\n1. Go to My Borrows from the menu\n2. Find the issued book\n3. Click the Return button\n4. A Return QR code is generated\n5. Go to the library counter\n6. Show the Return QR to the librarian\n7. They scan it and confirm the return\n\nYour fine (if any) will be shown before you return."),
        (['fine','penalty','late return','overdue','kitna fine','late fee','how much fine','fine kitna','jukrmana'], f"Fine Policy:\n• Loan period: {BORROW_DAYS} days from issue date\n• Fine: Rs.{FINE_PER_DAY} per day after the due date\n• Fine is calculated automatically\n• Check your fine in My Borrows\n• Pay fine at the library counter when returning"),
        (['due date','when to return','return date','return by','last date','kab return','due kab hai'], f"Your due date is {BORROW_DAYS} days from when the librarian issued the book.\n\nSee your exact due date in:\n• My Borrows page\n• The email sent when book was issued\n• Your Borrow QR page\n\nFine of Rs.{FINE_PER_DAY}/day applies after the due date."),
        (['qr code','qr','token','show qr','borrow qr','collect book','where is qr','qr kahan hai'], "Your QR code is in My Borrows.\n\nSteps:\n1. Click My Borrows in the menu\n2. Find your book with status Collect at Counter\n3. Click QR Code button\n4. Show this QR to the librarian\n\nThe librarian scans it with their phone camera and it opens the system automatically."),
        (['queue','waiting list','waitlist','not available','unavailable','join queue','in queue','queue mein'], "Queue System:\n\nIf a book has 0 copies available:\n1. Click Join Queue on the book page\n2. You are added to the waiting list\n3. Your position is shown immediately\n4. When another student returns the book, you get an email\n5. A new QR code is generated for you\n6. Visit the counter within 3 days to collect\n\nQueue works on first-come first-served basis."),
        (['library card','my card','id card','digital card','identity','card kahan hai'], "Your Digital Library Card is in the My Card menu.\n\nIt shows:\n• Your name and photo\n• Your role (Student or Teacher)\n• Your year and trade\n• Currently borrowed books\n• A QR code for counter verification\n\nThe librarian can scan your card QR with their phone to look up your profile."),
        (['register','sign up','registration','create account','new account','kaise register'], "Registration Steps:\n1. Go to the Register page\n2. Select Student or Teacher\n3. Fill in your details and upload a profile photo (required)\n4. Set a strong password\n5. Submit the form\n6. Check your email for the OTP\n7. Enter the OTP to verify your email\n8. Wait for admin approval\n9. You will receive an approval email\n10. Login and start borrowing!"),
        (['otp','one time password','verification code','otp nahi aaya','resend otp','otp not received'], "OTP is a 6-digit code sent to your email.\n\nIf you did not receive it:\n• Check your spam/junk folder\n• Make sure you entered the correct email\n• OTP expires in 10 minutes\n• Go back and try again to get a new OTP\n\nContact the librarian if it still does not work."),
        (['pending','approval','not approved','waiting for approval','account pending','admin approval','approved nahi'], "Your account is pending admin approval.\n\nThis is normal — every new account is reviewed by the librarian.\n\nWhat to do:\n• Wait for the approval email\n• Check your inbox and spam folder\n• If it has been more than 24 hours, visit the library counter"),
        (['forgot password','reset password','change password','password bhool gaya','lost password','password nahi pata'], "To reset your password:\n1. Go to the Login page\n2. Click Forgot Password\n3. Enter your registered email\n4. Check your email for the OTP\n5. Enter the OTP\n6. Set your new password\n\nPassword must have: 8+ chars, uppercase, number, special character."),
        (['search','find book','how to search','search kaise','book dhundna','look for book'], "To search for a book:\n1. Go to the Books page\n2. Type in the search bar (title, author, or trade)\n3. Search works even with spelling mistakes\n4. Use the Trade filter for your branch\n5. Use the Semester filter\n6. Click the microphone for voice search"),
        (['semester','trade','branch','cse','ece','mechanical','electrical','civil','electronics','computer science'], "Books are organized by Trade and Semester.\n\nTo find books for your branch:\n1. Go to the Books page\n2. Type your trade name (e.g. Computer Science)\n3. OR use the Trade filter dropdown\n4. Combine with Semester filter\n\nWorks for: CSE, ECE, Mechanical, Electrical, Civil, Electronics etc."),
        (['rules','policy','niyam','library policy','guidelines','regulations'], f"Library Rules:\n\n• Maximum {max_b} books at one time\n• Loan period: {BORROW_DAYS} days\n• Fine: Rs.{FINE_PER_DAY} per day for overdue books\n• Email OTP verification required\n• Admin approval required before first login\n• Profile photo required at registration\n• Books must be returned in good condition\n• Lost books must be reported immediately"),
        (['hours','timing','time','open','close','kab khulta','library time','working hours','library band'], "Library Hours:\n\nMonday to Saturday: 9:00 AM to 5:00 PM\nSunday: Closed\nPublic Holidays: Closed\n\nArrive before 4:30 PM for counter transactions."),
        (['contact','librarian','support','who to contact','kahan milenge'], "To contact the librarian:\n\n• Visit the library counter\n• Hours: Monday to Saturday, 9 AM to 5 PM\n\nFor account issues like password or registration, use the Forgot Password option on the login page."),
        (['book not issued','scan not working','counter problem','qr not scanning'], "If the QR is not scanning:\n\n1. Show the token code (BORROW-XXXXXXXX) instead\n2. The librarian can enter it manually in the admin panel\n3. Increase your screen brightness\n4. If the problem continues, ask the librarian to check directly"),
        (['book damaged','lost book','damaged book','book lost','kitab kho gayi'], "If a book is damaged or lost:\n\n• Report to the librarian immediately at the counter\n• Do NOT try to return it through the app without informing\n• Replacement cost will be decided by the librarian"),
        (['thank','thanks','thank you','shukriya','dhanyavad','tysm'], f"You are welcome!\n\nHappy to help. Visit {APP_NAME} anytime you need help. Happy reading!"),
        (['bye','goodbye','ok bye','that is all','nothing else','alvida'], f"Goodbye!\n\nHave a great day. Come back anytime you need help. Happy reading!"),
    ]
    for keywords, reply in responses:
        if any(k in msg for k in keywords):
            return jsonify({'response': reply, 'type': 'smart'})
    return jsonify({'response': f"I am the {APP_NAME} assistant. I can help you with:\n\n• Borrowing and returning books\n• Fines and due dates\n• Queue and reservation\n• Registration and account approval\n• Library rules and hours\n• Searching and finding books\n• Library card and QR codes\n\nType your question in simple words, or visit the library counter for direct help.", 'type': 'fallback'})

@app.route('/api/search-suggestions')
@login_required
def search_suggestions():
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])
    try:
        cache_key = f"search_suggestions:{q.lower()}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return jsonify(cached)
        q_safe = q.replace(',', ' ').strip()
        q_like = f'%{q_safe}%'
        r = (supabase.table('books')
             .select('title, author, trade')
             .or_(f'title.ilike.{q_like},author.ilike.{q_like},trade.ilike.{q_like}')
             .limit(6)
             .execute())
        results = r.data or []
        payload = [{'title': b.get('title', ''), 'author': b.get('author', ''), 'trade': b.get('trade', '')} for b in results]
        _cache_set(cache_key, payload)
        return jsonify(payload)
    except:
        return jsonify([])

# ═══ ADMIN ROUTES ═══

@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    try:
        stats = supabase.rpc('admin_dashboard_stats').execute().data or {}
        total_users       = stats.get('total_users', 0)
        total_books       = stats.get('total_books', 0)
        active_borrows    = stats.get('active_borrows', 0)
        pending_approvals = stats.get('pending_approvals', 0)
        pending_issues    = stats.get('pending_issues', 0)
        pending_returns   = stats.get('pending_returns', 0)
        recent_br = supabase.table('borrows').select('*').order('created_at', desc=True).limit(3).execute().data or []
        overdue_r = supabase.table('borrows').select('*').eq('status', 'issued').execute().data or []
        
        # Filter overdue first
        overdue_items_raw = []
        for b in overdue_r:
            fine = calculate_fine(b.get('due_date'))
            if fine > 0:
                b['fine'] = fine
                overdue_items_raw.append(b)
        overdue_items_raw = overdue_items_raw[:5]

        # Bulk fetch
        user_ids = list(set([b['user_id'] for b in recent_br if b.get('user_id')] + [b['user_id'] for b in overdue_items_raw if b.get('user_id')]))
        book_ids = list(set([b['book_id'] for b in recent_br if b.get('book_id')] + [b['book_id'] for b in overdue_items_raw if b.get('book_id')]))

        users_map = {}
        if user_ids:
            ur = supabase.table('users').select('id, name, email').in_('id', user_ids).execute()
            users_map = {u['id']: u for u in (ur.data or [])}

        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}

        recent_borrows = []
        for b in recent_br:
            b['user'] = users_map.get(b['user_id'], {})
            b['book'] = books_map.get(b['book_id'], {})
            b['current_fine'] = calculate_fine(b.get('due_date')) if b.get('status') == 'issued' else (b.get('fine') or 0)
            recent_borrows.append(b)

        pending_users = supabase.table('users').select('*').eq('is_approved', False).eq('is_verified', True).order('created_at', desc=True).limit(5).execute().data or []

        overdue_items = []
        for b in overdue_items_raw:
            b['user'] = users_map.get(b['user_id'], {})
            b['book'] = books_map.get(b['book_id'], {})
            overdue_items.append(b)
        return render_template('admin/dashboard.html', total_users=total_users, total_books=total_books, active_borrows=active_borrows, pending_approvals=pending_approvals, pending_issues=pending_issues, pending_returns=pending_returns, recent_borrows=recent_borrows, pending_users=pending_users, overdue_items=overdue_items[:5])
    except Exception as e:
        flash(f'Dashboard error: {e}', 'danger')
        return render_template('admin/dashboard.html', total_users=0, total_books=0, active_borrows=0, pending_approvals=0, pending_issues=0, pending_returns=0, recent_borrows=[], pending_users=[], overdue_items=[])

@app.route('/admin/users')
@admin_required
def admin_users():
    user_type = request.args.get('user_type', '')
    year      = request.args.get('year', '')
    trade_f   = request.args.get('trade', '')
    search    = request.args.get('q', '')
    status    = request.args.get('status', '')
    try:
        q = supabase.table('users').select('*').eq('role', 'user')
        if user_type: q = q.eq('user_type', user_type)
        if year: q = q.eq('year', year)
        if trade_f: q = q.ilike('trade', f'%{trade_f}%')
        if status == 'pending':
            q = q.eq('is_approved', False).eq('is_verified', True)
        elif status == 'approved':
            q = q.eq('is_approved', True)

        q_safe = search.replace(',', ' ').strip()
        if q_safe:
            q_like = f'%{q_safe}%'
            q = q.or_(f'name.ilike.{q_like},email.ilike.{q_like},reg_number.ilike.{q_like}')

        users = q.order('created_at', desc=True).execute().data or []

        if status == 'defaulters':
            all_br = supabase.table('borrows').select('user_id', 'due_date').eq('status', 'issued').execute().data or []
            d_ids  = set(b['user_id'] for b in all_br if calculate_fine(b.get('due_date')) > 0)
            users  = [u for u in users if u['id'] in d_ids]

        user_ids = [u['id'] for u in users]
        borrow_counts = {uid: 0 for uid in user_ids}
        if user_ids:
            br_rows = (supabase.table('borrows')
                      .select('user_id')
                      .in_('user_id', user_ids)
                      .in_('status', ['issued', 'approved_pending_issue', 'return_pending'])
                      .execute().data or [])
            for row in br_rows:
                uid = row.get('user_id')
                borrow_counts[uid] = borrow_counts.get(uid, 0) + 1
        for u in users:
            u['borrow_count'] = borrow_counts.get(u['id'], 0)
        return render_template('admin/users.html', users=users, filters={'user_type': user_type, 'year': year, 'trade': trade_f, 'search': search, 'status': status})
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('admin/users.html', users=[], filters={})

@app.route('/admin/approve/<user_id>', methods=['POST'])
@admin_required
def admin_approve_user(user_id):
    try:
        r = supabase.table('users').select('name', 'email').eq('id', user_id).execute()
        if not r.data:
            flash('User not found.', 'danger')
            return redirect(url_for('admin_users'))
        u = r.data[0]
        supabase.table('users').update({'is_approved': True}).eq('id', user_id).execute()
        send_email(u['email'], f'{APP_NAME} — Account Approved!', email_admin_approval(u['name']))
        flash(f'{u["name"]} approved.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(request.referrer or url_for('admin_users'))

@app.route('/admin/reject/<user_id>', methods=['POST'])
@admin_required
def admin_reject_user(user_id):
    try:
        ur = supabase.table('users').select('name', 'email').eq('id', user_id).execute()
        supabase.table('users').update({'is_active': False}).eq('id', user_id).execute()
        if ur.data:
            send_email(ur.data[0]['email'], 'Registration Update', email_account_rejected(ur.data[0]['name']))
        flash('User rejected.', 'info')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('admin_users'))

@app.route('/admin/user-detail/<user_id>')
@admin_required
def admin_user_detail(user_id):
    try:
        ur = supabase.table('users').select('*').eq('id', user_id).execute()
        if not ur.data:
            flash('User not found.', 'danger')
            return redirect(url_for('admin_users'))
        user = ur.data[0]
        br_data = supabase.table('borrows').select('*').eq('user_id', user_id).order('created_at', desc=True).execute().data or []
        
        book_ids = list(set(b['book_id'] for b in br_data if b.get('book_id')))
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, author').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}
            
        borrows = []
        for b in br_data:
            b['book'] = books_map.get(b['book_id'], {})
            b['current_fine'] = calculate_fine(b.get('due_date')) if b.get('status') == 'issued' else (b.get('fine') or 0)
            borrows.append(b)
        return render_template('admin/user_detail.html', user=user, borrows=borrows, card_qr=generate_qr_base64(f"LIBCARD-{user_id}"))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('admin_users'))

@app.route('/admin/books')
@admin_required
def admin_books():
    search   = request.args.get('q', '').strip()
    page     = max(1, int(request.args.get('page', 1)))
    per_page = 15
    offset   = (page - 1) * per_page
    try:
        q_safe = search.replace(',', ' ').strip()
        q_like = f'%{q_safe}%'
        q = supabase.table('books').select('*', count='exact')  # type: ignore
        if q_safe:
            q = q.or_(f'title.ilike.{q_like},author.ilike.{q_like},trade.ilike.{q_like}')
        r = q.order('title').range(offset, offset + per_page - 1).execute()
        books_data = r.data or []
        total = r.count or 0
        return render_template('admin/books.html', books=books_data, page=page, total_pages=max(1, (total + per_page - 1) // per_page), total=total, search=search)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('admin/books.html', books=[], page=1, total_pages=1, total=0, search=search)

@app.route('/admin/add-book', methods=['GET', 'POST'])
@admin_required
def admin_add_book():
    if request.method == 'POST':
        try:
            qty = max(1, int(request.form.get('total_quantity', 1)))
            cover_file = request.files.get('cover_image')
            cover_url  = None
            if cover_file and cover_file.filename:
                cover_url = upload_to_cloudinary(cover_file, folder='mylibrary/books')
            data = {
                'title': request.form.get('title', '').strip(),
                'author': request.form.get('author', '').strip(),
                'description': request.form.get('description', '').strip(),
                'cover_url': cover_url,
                'trade': request.form.get('trade', '').strip(),
                'semester': request.form.get('semester', '').strip(),
                'total_quantity': qty,
                'available_quantity': qty
            }
            if not data['title']:
                flash('Book title is required.', 'danger')
                return render_template('admin/add_book.html', form_data=request.form)
            supabase.table('books').insert(data).execute()
            flash('Book added successfully!', 'success')
            return redirect(url_for('admin_books'))
        except Exception as e:
            flash(f'Error: {e}', 'danger')
    return render_template('admin/add_book.html', form_data={})

@app.route('/admin/edit-book/<book_id>', methods=['GET', 'POST'])
@admin_required
def admin_edit_book(book_id):
    try:
        br = supabase.table('books').select('*').eq('id', book_id).execute()
        if not br.data:
            flash('Book not found.', 'danger')
            return redirect(url_for('admin_books'))
        book = br.data[0]
        if request.method == 'POST':
            new_qty   = max(0, int(request.form.get('total_quantity', book['total_quantity'])))
            qty_diff  = new_qty - book['total_quantity']
            new_avail = max(0, book['available_quantity'] + qty_diff)
            cover_file = request.files.get('cover_image')
            cover_url  = book.get('cover_url')
            if cover_file and cover_file.filename:
                new_url = upload_to_cloudinary(cover_file, folder='mylibrary/books')
                if new_url:
                    cover_url = new_url
            data = {
                'title': request.form.get('title', '').strip(),
                'author': request.form.get('author', '').strip(),
                'description': request.form.get('description', '').strip(),
                'cover_url': cover_url,
                'trade': request.form.get('trade', '').strip(),
                'semester': request.form.get('semester', '').strip(),
                'total_quantity': new_qty,
                'available_quantity': new_avail
            }
            supabase.table('books').update(data).eq('id', book_id).execute()
            flash('Book updated!', 'success')
            return redirect(url_for('admin_books'))
        return render_template('admin/edit_book.html', book=book)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('admin_books'))

@app.route('/admin/delete-book/<book_id>', methods=['POST'])
@admin_required
def admin_delete_book(book_id):
    try:
        if (supabase.table('borrows').select('id', count='exact').eq('book_id', book_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute().count or 0) > 0:  # type: ignore
            flash('Cannot delete book with active borrows.', 'danger')
            return redirect(url_for('admin_books'))
        supabase.table('reservations').delete().eq('book_id', book_id).execute()
        supabase.table('borrows').delete().eq('book_id', book_id).execute()
        supabase.table('books').delete().eq('id', book_id).execute()
        flash('Book deleted.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('admin_books'))

@app.route('/admin/borrows')
@admin_required
def admin_borrows():
    status_f = request.args.get('status', '')
    try:
        q = supabase.table('borrows').select('*').order('created_at', desc=True)
        if status_f: q = q.eq('status', status_f)
        result = q.execute()
        borrows_data = result.data or []
        user_ids = list(set(b['user_id'] for b in borrows_data if b.get('user_id')))
        book_ids = list(set(b['book_id'] for b in borrows_data if b.get('book_id')))
        
        users_map = {}
        if user_ids:
            ur = supabase.table('users').select('id, name, email, reg_number, year, trade, user_type').in_('id', user_ids).execute()
            users_map = {u['id']: u for u in (ur.data or [])}
            
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, author, cover_url').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}

        borrows = []
        for b in borrows_data:
            b['user'] = users_map.get(b['user_id'], {})
            b['book'] = books_map.get(b['book_id'], {})
            b['current_fine'] = calculate_fine(b.get('due_date')) if b.get('status') == 'issued' else (b.get('fine') or 0)
            borrows.append(b)
        return render_template('admin/borrows.html', borrows=borrows, status_filter=status_f)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('admin/borrows.html', borrows=[], status_filter=status_f)


@app.route('/admin/check-token', methods=['POST'])
@admin_required
def admin_check_token():
    token = (request.json or {}).get('token', '').strip()
    if not token:
        return jsonify({'error': 'No token'}), 400
    try:
        if token.startswith('BORROW-'):
            r = supabase.table('borrows').select('*').eq('token', token).execute()
            if not r.data: return jsonify({'error': 'Token not found'}), 404
            b = r.data[0]
            if b['status'] != 'approved_pending_issue':
                return jsonify({'error': f'Already used (status: {b["status"]})'}), 400
            ur   = supabase.table('users').select('*').eq('id', b['user_id']).execute()
            bk   = supabase.table('books').select('*').eq('id', b['book_id']).execute()
            user = ur.data[0] if ur.data else {}
            book = bk.data[0] if bk.data else {}
            cb   = supabase.table('borrows').select('*').eq('user_id', user.get('id', '')).eq('status', 'issued').execute()
            curr = []
            for cb_item in (cb.data or []):
                b2 = supabase.table('books').select('title').eq('id', cb_item['book_id']).execute()
                curr.append(b2.data[0]['title'] if b2.data else 'Unknown')
            return jsonify({'type': 'borrow', 'borrow_id': b['id'],
                'user': {'name': user.get('name'), 'email': user.get('email'), 'user_type': user.get('user_type'), 'year': user.get('year'), 'trade': user.get('trade'), 'reg_number': user.get('reg_number'), 'profile_image_url': user.get('profile_image_url')},
                'book': {'title': book.get('title'), 'author': book.get('author'), 'cover_url': book.get('cover_url')},
                'current_books': curr, 'card_qr': generate_qr_base64(f"LIBCARD-{user.get('id', '')}"),
                'due_date': (utcnow() + timedelta(days=BORROW_DAYS)).strftime('%d %B %Y')})
        elif token.startswith('RETURN-'):
            r = supabase.table('borrows').select('*').eq('return_token', token).execute()
            if not r.data: return jsonify({'error': 'Return token not found'}), 404
            b = r.data[0]
            if b['status'] != 'return_pending': return jsonify({'error': f'Invalid status: {b["status"]}'}), 400
            ur = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
            bk = supabase.table('books').select('title', 'author').eq('id', b['book_id']).execute()
            return jsonify({'type': 'return', 'borrow_id': b['id'], 'user': ur.data[0] if ur.data else {}, 'book': bk.data[0] if bk.data else {}, 'due_date': fmt_date(b.get('due_date', '')), 'borrow_date': fmt_date(b.get('borrow_date', '')), 'fine': calculate_fine(b.get('due_date'))})
        elif token.startswith('LIBCARD-'):
            user_id = token[len('LIBCARD-'):]
            ur = supabase.table('users').select('*').eq('id', user_id).execute()
            if not ur.data: return jsonify({'error': 'User not found'}), 404
            user = ur.data[0]
            br = supabase.table('borrows').select('*').eq('user_id', user_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute()
            active_books = []
            for b in (br.data or []):
                bk   = supabase.table('books').select('title').eq('id', b['book_id']).execute()
                fine = calculate_fine(b.get('due_date')) if b.get('status') == 'issued' else 0
                active_books.append({'title': bk.data[0]['title'] if bk.data else 'Unknown', 'status': b['status'], 'due_date': fmt_date(b.get('due_date', '')), 'fine': fine})
            return jsonify({'type': 'library_card', 'user': {'name': user.get('name'), 'email': user.get('email'), 'user_type': user.get('user_type'), 'year': user.get('year'), 'trade': user.get('trade'), 'reg_number': user.get('reg_number'), 'profile_image_url': user.get('profile_image_url')}, 'active_books': active_books, 'borrow_count': len(active_books)})
        return jsonify({'error': 'Invalid token format'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/admin/confirm-issue', methods=['POST'])
@admin_required
def admin_confirm_issue():
    borrow_id = (request.json or {}).get('borrow_id')
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).execute()
        if not r.data: return jsonify({'error': 'Not found'}), 404
        b = r.data[0]
        if b['status'] != 'approved_pending_issue': return jsonify({'error': 'Invalid status'}), 400
        now = utcnow()
        due = now + timedelta(days=BORROW_DAYS)
        supabase.table('borrows').update({
            'status': 'issued',
            'borrow_date': now.isoformat(),
            'due_date': due.isoformat(),
            'qr_scanned': True,
            'approved_at': now.isoformat()
        }).eq('id', borrow_id).execute()
        return jsonify({'success': True, 'due_date': due.strftime('%d %B %Y')})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/admin/confirm-return', methods=['POST'])
@admin_required
def admin_confirm_return():
    borrow_id = (request.json or {}).get('borrow_id')
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).execute()
        if not r.data: return jsonify({'error': 'Not found'}), 404
        b = r.data[0]
        if b['status'] != 'return_pending': return jsonify({'error': 'Invalid status'}), 400
        now  = utcnow()
        fine = calculate_fine(b.get('due_date'), now)
        supabase.table('borrows').update({'status': 'returned', 'return_date': now.isoformat(), 'fine': fine}).eq('id', borrow_id).execute()
        bk = supabase.table('books').select('available_quantity', 'total_quantity', 'title').eq('id', b['book_id']).execute()
        if bk.data:
            bd = bk.data[0]
            supabase.table('books').update({'available_quantity': min(bd['total_quantity'], bd['available_quantity'] + 1)}).eq('id', b['book_id']).execute()
            qr = supabase.table('reservations').select('*').eq('book_id', b['book_id']).eq('status', 'waiting').order('created_at').limit(1).execute()
            if qr.data:
                nq = qr.data[0]; tk = generate_token('BORROW')
                supabase.table('borrows').insert({'user_id': nq['user_id'], 'book_id': b['book_id'], 'token': tk, 'status': 'approved_pending_issue', 'created_at': now.isoformat() + 'Z'}).execute()
                supabase.table('reservations').update({'status': 'notified'}).eq('id', nq['id']).execute()
                ur = supabase.table('users').select('name', 'email').eq('id', nq['user_id']).execute()
                if ur.data:
                    send_email(ur.data[0]['email'], f'Book Available: {bd["title"]}', email_reservation_ready(ur.data[0]['name'], bd['title'], tk))
        ur  = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
        bk2 = supabase.table('books').select('title').eq('id', b['book_id']).execute()
        if ur.data and bk2.data:
            send_email(ur.data[0]['email'], 'Book Returned Successfully', email_return_success(ur.data[0]['name'], bk2.data[0]['title'], fine))
        return jsonify({'success': True, 'fine': fine})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/admin/process/<token>')
@admin_required
def admin_process_token(token):
    token = token.strip().upper()
    try:
        if token.startswith('BORROW-'):
            r = supabase.table('borrows').select('*').eq('token', token).execute()
            if not r.data:
                return render_template('admin/process_token.html', error='Token not found. May have been already used.', token=token)
            b = r.data[0]
            if b['status'] != 'approved_pending_issue':
                return render_template('admin/process_token.html', error=f'Already processed (status: {b["status"].replace("_"," ")})', token=token)
            ur   = supabase.table('users').select('*').eq('id', b['user_id']).execute()
            bk   = supabase.table('books').select('*').eq('id', b['book_id']).execute()
            user = ur.data[0] if ur.data else {}
            book = bk.data[0] if bk.data else {}
            cb   = supabase.table('borrows').select('*').eq('user_id', user.get('id', '')).eq('status', 'issued').execute()
            curr = []
            for cb_item in (cb.data or []):
                b2 = supabase.table('books').select('title').eq('id', cb_item['book_id']).execute()
                curr.append(b2.data[0]['title'] if b2.data else 'Unknown')
            due = (utcnow() + timedelta(days=BORROW_DAYS)).strftime('%d %B %Y')
            return render_template('admin/process_token.html', action='issue', token=token, borrow_id=b['id'], user=user, book=book, current_books=curr, due_date=due)
        elif token.startswith('RETURN-'):
            r = supabase.table('borrows').select('*').eq('return_token', token).execute()
            if not r.data:
                return render_template('admin/process_token.html', error='Return token not found.', token=token)
            b = r.data[0]
            if b['status'] != 'return_pending':
                return render_template('admin/process_token.html', error=f'Already processed (status: {b["status"].replace("_"," ")})', token=token)
            ur   = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
            bk   = supabase.table('books').select('title', 'author').eq('id', b['book_id']).execute()
            fine = calculate_fine(b.get('due_date'))
            return render_template('admin/process_token.html', action='return', token=token, borrow_id=b['id'], user=ur.data[0] if ur.data else {}, book=bk.data[0] if bk.data else {}, due_date=fmt_date(b.get('due_date', '')), borrow_date=fmt_date(b.get('borrow_date', '')), fine=fine)
        elif token.startswith('LIBCARD-'):
            user_id = token[len('LIBCARD-'):]
            ur = supabase.table('users').select('*').eq('id', user_id).execute()
            if not ur.data:
                return render_template('admin/process_token.html', error='User not found for this card.', token=token)
            user = ur.data[0]
            # Active borrows
            br_active = supabase.table('borrows').select('*').eq('user_id', user_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute()
            active = []
            for bw in (br_active.data or []):
                bk2  = supabase.table('books').select('title').eq('id', bw['book_id']).execute()
                fine = calculate_fine(bw.get('due_date')) if bw.get('status') == 'issued' else 0
                active.append({'title': bk2.data[0]['title'] if bk2.data else 'Unknown', 'status': bw['status'], 'due_date': fmt_date(bw.get('due_date', '')), 'fine': fine})
            # Full borrow history
            br_all = supabase.table('borrows').select('*').eq('user_id', user_id).order('created_at', desc=True).limit(20).execute()
            history = []
            for bw in (br_all.data or []):
                bk2 = supabase.table('books').select('title').eq('id', bw['book_id']).execute()
                history.append({
                    'title':       bk2.data[0]['title'] if bk2.data else 'Unknown',
                    'status':      bw['status'],
                    'borrow_date': fmt_date(bw.get('borrow_date', '')),
                    'return_date': fmt_date(bw.get('return_date', '')),
                    'due_date':    fmt_date(bw.get('due_date', '')),
                    'fine':        bw.get('fine') or 0
                })
            return render_template('admin/process_token.html', action='card', token=token, user=user, active_books=active, borrow_history=history)
        return render_template('admin/process_token.html', error='Unknown token format. Must start with BORROW-, RETURN-, or LIBCARD-', token=token)
    except Exception as e:
        return render_template('admin/process_token.html', error=f'Error: {str(e)}', token=token)


@app.route('/admin/process-return/<borrow_id>')
@admin_required
def admin_process_return_by_id(borrow_id):
    """Render return confirmation page by borrow id (manual counter return)."""
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).execute()
        if not r.data:
            return render_template('admin/process_token.html', error='Borrow record not found.', token=borrow_id)
        b = r.data[0]
        if b['status'] not in ['issued', 'return_pending']:
            return render_template('admin/process_token.html', error=f'Already processed (status: {b["status"].replace("_"," ")})', token=borrow_id)
        ur   = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
        bk   = supabase.table('books').select('title', 'author').eq('id', b['book_id']).execute()
        fine = calculate_fine(b.get('due_date'))
        return render_template('admin/process_token.html', action='return', token=b.get('return_token') or b.get('token'), borrow_id=b['id'], user=ur.data[0] if ur.data else {}, book=bk.data[0] if bk.data else {}, due_date=fmt_date(b.get('due_date', '')), borrow_date=fmt_date(b.get('borrow_date', '')), fine=fine)
    except Exception as e:
        return render_template('admin/process_token.html', error=f'Error: {str(e)}', token=borrow_id)

@app.route('/admin/process-action', methods=['POST'])
@admin_required
def admin_process_action():
    action    = request.form.get('action')
    borrow_id = request.form.get('borrow_id')
    try:
        if action == 'issue':
            r = supabase.table('borrows').select('*').eq('id', borrow_id).execute()
            if not r.data: flash('Borrow record not found.', 'danger'); return redirect(url_for('admin_counter_issue'))
            b   = r.data[0]
            now = utcnow()
            due = now + timedelta(days=BORROW_DAYS)
            supabase.table('borrows').update({
                'status': 'issued',
                'borrow_date': now.isoformat() + 'Z',
                'due_date': due.isoformat() + 'Z',
                'qr_scanned': True,
                'approved_at': now.isoformat() + 'Z'
            }).eq('id', borrow_id).execute()
            flash(f'Book issued! Due: {due.strftime("%d %B %Y")}', 'success')
        elif action == 'return':
            r = supabase.table('borrows').select('*').eq('id', borrow_id).execute()
            if not r.data: flash('Borrow record not found.', 'danger'); return redirect(url_for('admin_counter_issue'))
            b    = r.data[0]
            now  = utcnow()
            fine = calculate_fine(b.get('due_date'), now)
            supabase.table('borrows').update({'status': 'returned', 'return_date': now.isoformat() + 'Z', 'fine': fine}).eq('id', borrow_id).execute()
            bk = supabase.table('books').select('available_quantity', 'total_quantity', 'title').eq('id', b['book_id']).execute()
            if bk.data:
                bd = bk.data[0]
                supabase.table('books').update({'available_quantity': min(bd['total_quantity'], bd['available_quantity'] + 1)}).eq('id', b['book_id']).execute()
                qr = supabase.table('reservations').select('*').eq('book_id', b['book_id']).eq('status', 'waiting').order('created_at').limit(1).execute()
                if qr.data:
                    nq = qr.data[0]
                    supabase.table('reservations').update({'status': 'notified'}).eq('id', nq['id']).execute()
                    ur = supabase.table('users').select('name', 'email').eq('id', nq['user_id']).execute()
                    if ur.data:
                        send_email(ur.data[0]['email'], f'Book Available: {bd["title"]}', f"Hello {ur.data[0]['name']},\n\nThe book '{bd['title']}' you queued for is now available in stock. Please visit the library or use the website to borrow it before someone else does!")
            ur  = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
            bk2 = supabase.table('books').select('title').eq('id', b['book_id']).execute()
            if ur.data and bk2.data:
                send_email(ur.data[0]['email'], 'Book Returned Successfully', email_return_success(ur.data[0]['name'], bk2.data[0]['title'], fine))
            flash(f'Book returned! Fine: Rs.{fine}' if fine > 0 else 'Book returned! No fine.', 'success')
        return redirect(url_for('admin_counter_issue'))
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('admin_counter_issue'))

@app.route('/admin/promote')
@admin_required
def admin_promote():
    try:
        s3 = supabase.table('users').select('*').eq('user_type', 'student').eq('year', '3rd').eq('is_active', True).execute().data or []
        s2 = supabase.table('users').select('*').eq('user_type', 'student').eq('year', '2nd').eq('is_active', True).execute().data or []
        s1 = supabase.table('users').select('*').eq('user_type', 'student').eq('year', '1st').eq('is_active', True).execute().data or []
        return render_template('admin/promote.html', students_3rd=s3, students_2nd=s2, students_1st=s1)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('admin/promote.html', students_3rd=[], students_2nd=[], students_1st=[])

@app.route('/admin/do-promote', methods=['POST'])
@admin_required
def admin_do_promote():
    from_year = request.form.get('from_year')
    excluded  = request.form.getlist('exclude')
    year_map  = {'3rd': 'passout', '2nd': '3rd', '1st': '2nd'}
    to_year   = year_map.get(from_year or '')
    if not to_year:
        flash('Invalid year.', 'danger')
        return redirect(url_for('admin_promote'))
    try:
        students = supabase.table('users').select('id', 'name').eq('user_type', 'student').eq('year', from_year).eq('is_active', True).execute().data or []
        promoted = 0
        for s in students:
            if s['id'] in excluded: continue
            if to_year == 'passout':
                # Check no active borrows before deleting
                active_count = supabase.table('borrows').select('id', count='exact').eq('user_id', s['id']).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute().count or 0  # type: ignore
                if active_count > 0:
                    flash(f'{s["name"]} has active borrows — cannot passout. Ask them to return books first.', 'warning')
                    continue
                supabase.table('reservations').delete().eq('user_id', s['id']).execute()
                supabase.table('borrows').delete().eq('user_id', s['id']).execute()
                supabase.table('users').delete().eq('id', s['id']).execute()
            else:
                supabase.table('users').update({'year': to_year}).eq('id', s['id']).execute()
            promoted += 1
        flash(f'Promoted {promoted} students from {from_year} to {to_year}.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('admin_promote'))

@app.route('/admin/delete-user/<user_id>', methods=['POST'])
@admin_required
def admin_delete_user(user_id):
    try:
        if (supabase.table('borrows').select('id', count='exact').eq('user_id', user_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute().count or 0) > 0:  # type: ignore
            ur = supabase.table('users').select('name', 'email').eq('id', user_id).execute()
            if ur.data:
                u = ur.data[0]
                send_email(u['email'], 'Account Deletion Prevented', email_deletion_prevented(u['name']))
            flash('Cannot delete user with pending borrows. Reminder sent.', 'danger')
            return redirect(url_for('admin_users'))
        supabase.table('reservations').delete().eq('user_id', user_id).execute()
        supabase.table('borrows').delete().eq('user_id', user_id).execute()
        supabase.table('users').delete().eq('id', user_id).execute()
        flash('User deleted.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('admin_users'))

@app.route('/admin/analytics')
@admin_required
def admin_analytics():
    try:
        total_users   = supabase.table('users').select('id', count='exact').eq('role', 'user').execute().count or 0  # type: ignore
        total_books   = supabase.table('books').select('id', count='exact').execute().count or 0  # type: ignore
        total_borrows = supabase.table('borrows').select('id', count='exact').execute().count or 0  # type: ignore
        total_fines   = sum((b.get('fine') or 0) for b in (supabase.table('borrows').select('fine').eq('status', 'returned').execute().data or []))
        return render_template('admin/analytics.html', total_users=total_users, total_books=total_books, total_borrows=total_borrows, total_fines=total_fines)
    except Exception as e:
        flash(f'Error: {e}', 'danger')
        return render_template('admin/analytics.html', total_users=0, total_books=0, total_borrows=0, total_fines=0)

@app.route('/admin/monthly-report')
@admin_required
def admin_monthly_report():
    try:
        now = utcnow()
        year = int(request.args.get('year', now.year))
        month = int(request.args.get('month', now.month))
        
        # Calculate start and end dates
        start_date = datetime(year, month, 1, tzinfo=timezone.utc)
        if month == 12:
            end_date = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            end_date = datetime(year, month + 1, 1, tzinfo=timezone.utc)
            
        # Fetch borrows within the month
        borrows_data = supabase.table('borrows').select('*').gte('created_at', start_date.isoformat()).lt('created_at', end_date.isoformat()).execute().data or []
        
        total_borrows = len(borrows_data)
        
        # Fine collected
        fine_collected = sum((b.get('fine') or 0) for b in borrows_data if b.get('status') == 'returned')
        
        # Bulk fetch users and books
        user_ids = list(set(b['user_id'] for b in borrows_data if b.get('user_id')))
        book_ids = list(set(b['book_id'] for b in borrows_data if b.get('book_id')))
        
        users_map = {}
        if user_ids:
            ur = supabase.table('users').select('id, name, email, reg_number, user_type').in_('id', user_ids).execute()
            users_map = {u['id']: u for u in (ur.data or [])}
            
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, author').in_('id', book_ids).execute()
            books_map = {b['id']: b for b in (bk.data or [])}
            
        report_borrows = []
        user_borrow_count = {}
        for b in borrows_data:
            b['user'] = users_map.get(b['user_id'], {})
            b['book'] = books_map.get(b['book_id'], {})
            report_borrows.append(b)
            
            uid = b['user_id']
            if uid:
                user_borrow_count[uid] = user_borrow_count.get(uid, 0) + 1
                
        # Top Borrowers
        top_uids = sorted(user_borrow_count.keys(), key=lambda k: user_borrow_count[k], reverse=True)[:5]
        top_borrowers = [{'user': users_map.get(uid, {}), 'count': user_borrow_count[uid]} for uid in top_uids]
        
        months = [(i, datetime(2026, i, 1).strftime('%B')) for i in range(1, 13)]
        years = [now.year - i for i in range(5)]
        
        return render_template('admin/monthly_report.html', 
            borrows=report_borrows, 
            total_borrows=total_borrows, 
            fine_collected=fine_collected, 
            top_borrowers=top_borrowers,
            current_month=month,
            current_year=year,
            months=months,
            years=years,
            month_name=datetime(year, month, 1).strftime('%B')
        )
    except Exception as e:
        flash(f'Error generating report: {e}', 'danger')
        return redirect(url_for('admin_analytics'))

@app.route('/admin/analytics-data')
@admin_required
def admin_analytics_data():
    try:
        labels, data = [], []
        for i in range(5, -1, -1):
            d  = utcnow() - timedelta(days=30 * i)
            ms = d.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            me = (utcnow() - timedelta(days=30 * (i - 1))).replace(day=1, hour=0, minute=0, second=0, microsecond=0) if i > 0 else utcnow()
            cr = supabase.table('borrows').select('id', count='exact').gte('created_at', ms.isoformat()).lt('created_at', me.isoformat()).execute()  # type: ignore
            data.append(cr.count or 0)
            labels.append(ms.strftime('%b %Y'))
        all_br = supabase.table('borrows').select('book_id').execute().data or []
        bc = {}
        for b in all_br: bc[b['book_id']] = bc.get(b['book_id'], 0) + 1
        top = sorted(bc.items(), key=lambda x: x[1], reverse=True)[:5]
        tl, td = [], []
        for bid, cnt in top:
            bk = supabase.table('books').select('title').eq('id', bid).execute()
            if bk.data: tl.append(bk.data[0]['title'][:25]); td.append(cnt)
        students = supabase.table('users').select('id', count='exact').eq('user_type', 'student').execute().count or 0  # type: ignore
        teachers = supabase.table('users').select('id', count='exact').eq('user_type', 'teacher').execute().count or 0  # type: ignore
        all_bks  = supabase.table('books').select('trade').execute().data or []
        tc = {}
        for b in all_bks:
            c = b.get('trade') or 'General'; tc[c] = tc.get(c, 0) + 1
        issued   = supabase.table('borrows').select('id', count='exact').eq('status', 'issued').execute().count or 0  # type: ignore
        returned = supabase.table('borrows').select('id', count='exact').eq('status', 'returned').execute().count or 0  # type: ignore
        pending  = supabase.table('borrows').select('id', count='exact').eq('status', 'approved_pending_issue').execute().count or 0  # type: ignore
        return jsonify({'monthly': {'labels': labels, 'data': data}, 'top_books': {'labels': tl, 'data': td}, 'user_types': {'students': students, 'teachers': teachers}, 'categories': {'labels': list(tc.keys()), 'data': list(tc.values())}, 'borrow_status': {'issued': issued, 'returned': returned, 'pending': pending}})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/admin/send-reminders', methods=['POST'])
@admin_required
def admin_send_reminders():
    """Send overdue reminder emails to all students with overdue books."""
    try:
        all_br = supabase.table('borrows').select('*').eq('status', 'issued').execute().data or []
        sent = 0
        for b in all_br:
            fine = calculate_fine(b.get('due_date'))
            if fine > 0:
                ur = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
                bk = supabase.table('books').select('title').eq('id', b['book_id']).execute()
                if ur.data and bk.data:
                    send_email(ur.data[0]['email'], f'Overdue: {bk.data[0]["title"]}', email_overdue(ur.data[0]['name'], bk.data[0]['title'], fmt_date(b.get('due_date', '')), fine))
                    sent += 1
        flash(f'Sent {sent} reminders.', 'success')
    except Exception as e:
        flash(f'Error: {e}', 'danger')
    return redirect(url_for('admin_dashboard'))


# ═══ TASK-1: COUNTER ISSUE ROUTES ═══

@app.route('/admin/counter-issue')
@admin_required
def admin_counter_issue():
    """Render the counter-issue page for walk-in book assignment."""
    try:
        # Fetch pending issues (online approved, awaiting collection)
        br_issue = supabase.table('borrows').select('*').eq('status', 'approved_pending_issue').execute().data or []
        br_return = supabase.table('borrows').select('*').eq('status', 'return_pending').execute().data or []

        user_ids = list({b['user_id'] for b in (br_issue + br_return) if b.get('user_id')})
        book_ids = list({b['book_id'] for b in (br_issue + br_return) if b.get('book_id')})

        users_map = {}
        books_map = {}
        if user_ids:
            ur = supabase.table('users').select('id, name, reg_number, email, user_type, year, profile_image_url').in_('id', user_ids).execute().data or []
            users_map = {u['id']: u for u in ur}
        if book_ids:
            bk = supabase.table('books').select('id, title, author, cover_url, trade').in_('id', book_ids).execute().data or []
            books_map = {b['id']: b for b in bk}

        pending_issues = []
        for b in br_issue:
            u_data = users_map.get(b['user_id'])
            bk_data = books_map.get(b['book_id'])
            if u_data and bk_data:
                b['user'] = u_data
                b['book'] = bk_data
                b['request_type'] = 'issue'
                pending_issues.append(b)

        pending_returns = []
        for b in br_return:
            u_data = users_map.get(b['user_id'])
            bk_data = books_map.get(b['book_id'])
            if u_data and bk_data:
                b['user'] = u_data
                b['book'] = bk_data
                b['fine'] = calculate_fine(b.get('due_date'))
                b['request_type'] = 'return'
                pending_returns.append(b)
    except Exception as e:
        pending_issues = []
        pending_returns = []
        print(f"Error fetching pending requests: {e}")
    return render_template('admin/counter_issue.html', pending_issues=pending_issues, pending_returns=pending_returns)


@app.route('/api/admin/counter-search-users')
@admin_required
def api_counter_search_users():
    """AJAX: Fuzzy search users (students + teachers) for counter issue."""
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])
    try:
        cache_key = f"counter_users:{q.lower()}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return jsonify(cached)
        q_safe = q.replace(',', ' ').strip()
        q_norm = re.sub(r'[^a-zA-Z0-9@._-]+', '', q)
        if len(q_safe) < 2 and len(q_norm) < 2:
            return jsonify([])
        q_like = f'%{q_safe}%'
        q_norm_like = f'%{q_norm}%' if q_norm else q_like
        or_parts = [
            f'name.ilike.{q_like}',
            f'email.ilike.{q_like}',
            f'reg_number.ilike.{q_like}',
            f'reg_number.ilike.{q_norm_like}',
        ]
        if q_norm.isdigit():
            or_parts.append(f'reg_number.eq.{q_norm}')
        users_q = (
            supabase.table('users')
            .select('id, name, email, user_type, year, trade, reg_number, profile_image_url, is_approved, is_active, is_blacklisted, blacklist_reason')
            .eq('role', 'user')
            .or_(','.join(or_parts))
            .limit(8)
        )
        users = users_q.execute().data or []

        user_ids = [u['id'] for u in users]
        active_map = {}
        running_fine_map = {}
        if user_ids:
            active_rows = supabase.table('borrows').select('user_id, status, due_date').in_('user_id', user_ids).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute().data or []
            for row in active_rows:
                uid = row.get('user_id')
                active_map[uid] = active_map.get(uid, 0) + 1
                if row.get('status') == 'issued':
                    running_fine_map[uid] = running_fine_map.get(uid, 0) + calculate_fine(row.get('due_date'))

        results = []
        for u in users:
            uid = u['id']
            results.append({
                'id': uid,
                'name': u.get('name'),
                'email': u.get('email'),
                'user_type': u.get('user_type'),
                'year': u.get('year'),
                'trade': u.get('trade'),
                'reg_number': u.get('reg_number'),
                'profile_image_url': u.get('profile_image_url'),
                'is_approved': u.get('is_approved', False),
                'is_active': u.get('is_active', True),
                'is_blacklisted': u.get('is_blacklisted', False),
                'blacklist_reason': u.get('blacklist_reason', ''),
                'active_borrows': active_map.get(uid, 0),
                'unpaid_fine': running_fine_map.get(uid, 0),
            })
        _cache_set(cache_key, results)
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/admin/user-active-borrows/<user_id>')
@admin_required
def api_user_active_borrows(user_id):
    """AJAX: Fetch active borrows for a student to allow immediate return."""
    try:
        borrows = supabase.table('borrows').select('*').eq('user_id', user_id).in_('status', ['issued', 'return_pending']).execute()
        rows = borrows.data or []
        book_ids = list({b['book_id'] for b in rows if b.get('book_id')})
        books_map = {}
        if book_ids:
            bk = supabase.table('books').select('id, title, cover_url').in_('id', book_ids).execute().data or []
            books_map = {b['id']: b for b in bk}

        active = []
        for b in rows:
            book = books_map.get(b['book_id'])
            if book:
                active.append({
                    'id': b['id'],
                    'book_title': book.get('title'),
                    'cover_url': book.get('cover_url'),
                    'due_date': fmt_date(b.get('due_date', '')),
                    'status': b.get('status'),
                    'fine': calculate_fine(b.get('due_date')) if b.get('status') == 'issued' else b.get('fine', 0)
                })
        return jsonify(active)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/admin/counter-search-books')
@admin_required
def api_counter_search_books():
    """AJAX: Fuzzy search books for counter issue (shows all including 0-stock)."""
    q = request.args.get('q', '').strip()
    if len(q) < 2:
        return jsonify([])
    try:
        cache_key = f"counter_books:{q.lower()}"
        cached = _cache_get(cache_key)
        if cached is not None:
            return jsonify(cached)
        q_safe = q.replace(',', ' ').strip()
        if len(q_safe) < 2:
            return jsonify([])
        q_like = f'%{q_safe}%'
        books_q = (
            supabase.table('books')
            .select('id, title, author, cover_url, trade, semester, available_quantity, total_quantity')
            .or_(f'title.ilike.{q_like},author.ilike.{q_like},trade.ilike.{q_like}')
            .limit(8)
        )
        books = books_q.execute().data or []
        results = [{
            'id': b['id'], 'title': b.get('title'), 'author': b.get('author'),
            'cover_url': b.get('cover_url'), 'trade': b.get('trade'),
            'semester': b.get('semester'),
            'available_quantity': b.get('available_quantity', 0),
            'total_quantity': b.get('total_quantity', 0),
        } for b in books]
        _cache_set(cache_key, results)
        return jsonify(results)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/admin/counter-issue', methods=['POST'])
@admin_required
def api_admin_counter_issue():
    """AJAX: Issue a book directly at the counter (no student QR needed)."""
    data    = request.json or {}
    user_id = data.get('user_id')
    book_id = data.get('book_id')
    if not user_id or not book_id:
        return jsonify({'error': 'Missing user_id or book_id'}), 400
    try:
        # Fetch book
        bk = supabase.table('books').select('*').eq('id', book_id).execute()
        if not bk.data:
            return jsonify({'error': 'Book not found'}), 404
        book = bk.data[0]
        if book['available_quantity'] <= 0:
            return jsonify({'error': f'"{book["title"]}" is out of stock. Cannot issue.'}), 400

        # Fetch user
        ur = supabase.table('users').select('*').eq('id', user_id).execute()
        if not ur.data:
            return jsonify({'error': 'User not found'}), 404
        user = ur.data[0]

        # Hard-block checks (blacklist / inactive)
        if user.get('is_blacklisted'):
            return jsonify({'error': f'Account is blacklisted: {user.get("blacklist_reason", "No reason given")}'}), 400
        if not user.get('is_active', True):
            return jsonify({'error': 'Account is deactivated.'}), 400

        # Prevent duplicate active borrow of same book
        dup = supabase.table('borrows').select('id').eq('user_id', user_id).eq('book_id', book_id).in_('status', ['issued', 'approved_pending_issue', 'return_pending']).execute()
        if dup.data:
            return jsonify({'error': f'User already has an active borrow/request for "{book["title"]}".'}), 400

        # Determine due date (teachers get BORROW_DAYS*2)
        days = BORROW_DAYS * 2 if user.get('user_type') == 'teacher' else BORROW_DAYS
        now  = utcnow()
        due  = now + timedelta(days=days)
        token = generate_token('BORROW')

        # Create borrow record — status=issued directly (librarian is the approval)
        br = supabase.table('borrows').insert({
            'user_id':    user_id,
            'book_id':    book_id,
            'token':      token,
            'status':     'issued',
            'issued_type': 'counter',
            'qr_scanned': True,
            'approved_at': now.isoformat() + 'Z',
            'borrow_date': now.isoformat() + 'Z',
            'due_date':    due.isoformat() + 'Z',
            'created_at':  now.isoformat() + 'Z',
        }).execute()

        # Deduct stock (Optimistic Locking)
        stock_update = supabase.table('books').update({
            'available_quantity': max(0, book['available_quantity'] - 1)
        }).eq('id', book_id).eq('available_quantity', book['available_quantity']).execute()

        if not stock_update.data:
            supabase.table('borrows').delete().eq('id', br.data[0]['id']).execute()
            return jsonify({'error': 'Race condition detected: Book stock changed. Please try again.'}), 409

        # Send confirmation email
        due_str = due.strftime('%d %B %Y')
        send_email(
            user['email'],
            f'Book Issued at Counter: {book["title"]}',
            email_borrow_approved(user['name'], book['title'], token, due_str)
        )

        return jsonify({
            'success': True,
            'token':    token,
            'due_date': due_str
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/admin/counter-return', methods=['POST'])
@admin_required
def api_admin_counter_return():
    """AJAX: Return a book directly at the counter (no QR needed)."""
    data    = request.json or {}
    user_id = data.get('user_id')
    book_id = data.get('book_id')
    if not user_id or not book_id:
        return jsonify({'error': 'Missing user_id or book_id'}), 400
    try:
        br = (supabase.table('borrows')
              .select('*')
              .eq('user_id', user_id)
              .eq('book_id', book_id)
              .in_('status', ['issued', 'return_pending'])
              .order('created_at', desc=True)
              .limit(1)
              .execute())
        if not br.data:
            return jsonify({'error': 'No active borrow found for this user and book.'}), 404
        b = br.data[0]

        now  = utcnow()
        fine = calculate_fine(b.get('due_date'), now)
        supabase.table('borrows').update({
            'status': 'returned',
            'return_date': now.isoformat() + 'Z',
            'fine': fine
        }).eq('id', b['id']).execute()

        bk = supabase.table('books').select('available_quantity', 'total_quantity', 'title').eq('id', b['book_id']).execute()
        if bk.data:
            bd = bk.data[0]
            supabase.table('books').update({
                'available_quantity': min(bd['total_quantity'], bd['available_quantity'] + 1)
            }).eq('id', b['book_id']).execute()
            qr = (supabase.table('reservations')
                  .select('*')
                  .eq('book_id', b['book_id'])
                  .eq('status', 'waiting')
                  .order('created_at')
                  .limit(1)
                  .execute())
            if qr.data:
                nq = qr.data[0]
                tk = generate_token('BORROW')
                supabase.table('borrows').insert({
                    'user_id': nq['user_id'],
                    'book_id': b['book_id'],
                    'token': tk,
                    'status': 'approved_pending_issue',
                    'created_at': now.isoformat() + 'Z'
                }).execute()
                supabase.table('reservations').update({'status': 'notified'}).eq('id', nq['id']).execute()
                ur = supabase.table('users').select('name', 'email').eq('id', nq['user_id']).execute()
                if ur.data:
                    send_email(ur.data[0]['email'], f'Book Available: {bd["title"]}', email_reservation_ready(ur.data[0]['name'], bd['title'], tk))

        ur  = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
        bk2 = supabase.table('books').select('title').eq('id', b['book_id']).execute()
        if ur.data and bk2.data:
            send_email(ur.data[0]['email'], 'Book Returned Successfully', email_return_success(ur.data[0]['name'], bk2.data[0]['title'], fine))

        return jsonify({'success': True, 'fine': fine})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/admin/return-borrow', methods=['POST'])
@admin_required
def api_admin_return_borrow():
    """AJAX: Return a borrow by id from admin pages (issued or return_pending)."""
    data = request.json or {}
    borrow_id = data.get('borrow_id')
    if not borrow_id:
        return jsonify({'error': 'Missing borrow_id'}), 400
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).execute()
        if not r.data:
            return jsonify({'error': 'Borrow not found'}), 404
        b = r.data[0]
        if b['status'] not in ['issued', 'return_pending']:
            return jsonify({'error': f'Invalid status: {b["status"]}'}), 400

        now  = utcnow()
        fine = calculate_fine(b.get('due_date'), now)
        supabase.table('borrows').update({
            'status': 'returned',
            'return_date': now.isoformat() + 'Z',
            'fine': fine
        }).eq('id', borrow_id).execute()

        bk = supabase.table('books').select('available_quantity', 'total_quantity', 'title').eq('id', b['book_id']).execute()
        if bk.data:
            bd = bk.data[0]
            supabase.table('books').update({
                'available_quantity': min(bd['total_quantity'], bd['available_quantity'] + 1)
            }).eq('id', b['book_id']).execute()
            qr = (supabase.table('reservations')
                  .select('*')
                  .eq('book_id', b['book_id'])
                  .eq('status', 'waiting')
                  .order('created_at')
                  .limit(1)
                  .execute())
            if qr.data:
                nq = qr.data[0]
                tk = generate_token('BORROW')
                supabase.table('borrows').insert({
                    'user_id': nq['user_id'],
                    'book_id': b['book_id'],
                    'token': tk,
                    'status': 'approved_pending_issue',
                    'created_at': now.isoformat() + 'Z'
                }).execute()
                supabase.table('reservations').update({'status': 'notified'}).eq('id', nq['id']).execute()
                ur = supabase.table('users').select('name', 'email').eq('id', nq['user_id']).execute()
                if ur.data:
                    send_email(ur.data[0]['email'], f'Book Available: {bd["title"]}', email_reservation_ready(ur.data[0]['name'], bd['title'], tk))

        ur  = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
        bk2 = supabase.table('books').select('title').eq('id', b['book_id']).execute()
        if ur.data and bk2.data:
            send_email(ur.data[0]['email'], 'Book Returned Successfully', email_return_success(ur.data[0]['name'], bk2.data[0]['title'], fine))

        return jsonify({'success': True, 'fine': fine})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ═══ TASK-2: CANCEL PENDING BORROW ═══

@app.route('/cancel-borrow/<borrow_id>', methods=['POST'])
@login_required
def cancel_borrow(borrow_id):
    """Student cancels their own pending borrow request (AJAX-friendly)."""
    uid = session['user_id']
    try:
        r = supabase.table('borrows').select('*').eq('id', borrow_id).eq('user_id', uid).execute()
        if not r.data:
            if request.is_json:
                return jsonify({'error': 'Borrow not found.'}), 404
            flash('Request not found.', 'danger')
            return redirect(url_for('my_borrows'))

        b = r.data[0]
        if b['status'] != 'approved_pending_issue':
            if request.is_json:
                return jsonify({'error': f'Cannot cancel — current status is "{b["status"]}". Contact librarian.'}), 400
            flash('Can only cancel pending requests. Contact librarian for others.', 'warning')
            return redirect(url_for('my_borrows'))

        # Delete borrow record
        supabase.table('borrows').delete().eq('id', borrow_id).execute()

        # Restore book quantity
        bk = supabase.table('books').select('available_quantity', 'total_quantity').eq('id', b['book_id']).execute()
        if bk.data:
            bd = bk.data[0]
            supabase.table('books').update({
                'available_quantity': min(bd['total_quantity'], bd['available_quantity'] + 1)
            }).eq('id', b['book_id']).execute()

        if request.is_json:
            return jsonify({'success': True, 'message': 'Request cancelled. Book is available again.'})
        flash('Request cancelled. Book is available again. ✅', 'success')
        return redirect(url_for('my_borrows'))
    except Exception as e:
        if request.is_json:
            return jsonify({'error': str(e)}), 500
        flash(f'Error: {e}', 'danger')
        return redirect(url_for('my_borrows'))


# ═══ TASK-3: COUNTDOWN TIMER API ═══

@app.route('/api/borrow-deadline/<borrow_id>')
@login_required
def api_borrow_deadline(borrow_id):
    """Return seconds remaining until collection_deadline for a borrow (used by countdown timer)."""
    uid = session['user_id']
    try:
        # Accept admin OR the borrow owner
        q = supabase.table('borrows').select('collection_deadline', 'status').eq('id', borrow_id)
        if session.get('role') != 'admin':
            q = q.eq('user_id', uid)
        r = q.execute()
        if not r.data:
            return jsonify({'error': 'Not found'}), 404
        b = r.data[0]
        if b['status'] != 'approved_pending_issue' or not b.get('collection_deadline'):
            return jsonify({'seconds_remaining': None, 'expired': False})
        dl   = datetime.fromisoformat(b['collection_deadline'].replace('Z', '+00:00')).replace(tzinfo=None)
        secs = (dl - utcnow()).total_seconds()
        return jsonify({'seconds_remaining': max(0, int(secs)), 'expired': secs <= 0})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ═══ TASK-3: AUTO-EXPIRY SCHEDULER ═══

def expire_uncollected_borrows():
    """
    Scheduler job (runs every 2 minutes): finds approved_pending_issue borrows
    whose collection_deadline has passed and qr_scanned=False, then:
    - Sets status='expired'
    - Restores book quantity
    - Sends cancellation email to student
    """
    if not supabase:
        return
    try:
        now   = utcnow()
        # Query borrows that are pending collection AND past deadline AND not scanned directly in DB
        rows  = supabase.table('borrows').select('*').eq('status', 'approved_pending_issue').eq('qr_scanned', False).lt('collection_deadline', now.isoformat() + 'Z').execute().data or []
        for b in rows:
            # Mark as expired
            supabase.table('borrows').update({'status': 'expired'}).eq('id', b['id']).execute()
            # Restore stock
            bk = supabase.table('books').select('available_quantity', 'total_quantity', 'title').eq('id', b['book_id']).execute()
            if bk.data:
                bd = bk.data[0]
                supabase.table('books').update({
                    'available_quantity': min(bd['total_quantity'], bd['available_quantity'] + 1)
                }).eq('id', b['book_id']).execute()
                # Notify next in queue
                qr = supabase.table('reservations').select('*').eq('book_id', b['book_id']).eq('status', 'waiting').order('created_at').limit(1).execute()
                if qr.data:
                    nq = qr.data[0]
                    tk = generate_token('BORROW')
                    supabase.table('borrows').insert({
                        'user_id': nq['user_id'], 'book_id': b['book_id'], 'token': tk,
                        'status': 'approved_pending_issue',
                        'issued_type': 'digital',
                        'collection_deadline': (now + timedelta(minutes=COLLECTION_DEADLINE_MINUTES)).isoformat() + 'Z',
                        'qr_scanned': False,
                        'created_at': now.isoformat() + 'Z'
                    }).execute()
                    supabase.table('reservations').update({'status': 'notified'}).eq('id', nq['id']).execute()
                    nr = supabase.table('users').select('name', 'email').eq('id', nq['user_id']).execute()
                    if nr.data:
                        send_email(nr.data[0]['email'], f'Book Available: {bd["title"]}',
                                   email_reservation_ready(nr.data[0]['name'], bd['title'], tk))
            # Email original user
            ur = supabase.table('users').select('name', 'email').eq('id', b['user_id']).execute()
            if ur.data:
                send_email(
                    ur.data[0]['email'],
                    'Your book reservation expired',
                    email_reservation_expired(ur.data[0]['name'], bd['title'] if bk.data else 'your book')
                )
        
        # Expire pending returns (revert to issued)
        rows_return = supabase.table('borrows').select('*').eq('status', 'return_pending').lt('collection_deadline', now.isoformat() + 'Z').execute().data or []
        for b in rows_return:
            supabase.table('borrows').update({'status': 'issued', 'return_token': None, 'collection_deadline': None}).eq('id', b['id']).execute()
            
        print(f'[Scheduler] expire_uncollected_borrows: processed {len(rows)} pending issues and {len(rows_return)} pending returns at {now}')
    except Exception as e:
        print(f'[Scheduler] Error in expire_uncollected_borrows: {e}')

def cleanup_old_history():
    try:
        two_months_ago = (utcnow() - timedelta(days=60)).isoformat() + 'Z'
        res = supabase.table('borrows').delete().eq('status', 'returned').lt('return_date', two_months_ago).execute()
        if res.data:
            print(f'[Scheduler] cleanup_old_history: deleted {len(res.data)} old records')
    except Exception as e:
        print(f'[Scheduler] Error in cleanup_old_history: {e}')


# Start scheduler when app starts (not in debug reload child process)
if _SCHEDULER_AVAILABLE:
    import os as _os
    if not _os.environ.get('WERKZEUG_RUN_MAIN'):   # avoids double-start in dev
        _scheduler = BackgroundScheduler(daemon=True)  # type: ignore
        _scheduler.add_job(expire_uncollected_borrows, 'interval', minutes=15, id='expire_borrows')  # type: ignore
        _scheduler.add_job(cleanup_old_history, 'interval', days=1, id='cleanup_history')  # type: ignore
        _scheduler.start()  # type: ignore
        print('[Scheduler] Auto-expiry scheduler started (every 15 minutes)')
else:
    print('[Scheduler] APScheduler not installed — auto-expiry disabled. Run: pip install apscheduler')


if __name__ == '__main__':
    port = int(os.getenv("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=False)

