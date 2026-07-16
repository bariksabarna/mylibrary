# 📚 MyLibrary — Smart & Modern Library Management System

[![Python Version](https://img.shields.io/badge/Python-3.10%2B-blue?style=for-the-badge&logo=python)](https://python.org)
[![Framework](https://img.shields.io/badge/Flask-3.0.3-green?style=for-the-badge&logo=flask)](https://flask.palletsprojects.com/)
[![Database](https://img.shields.io/badge/Supabase-PostgreSQL-orange?style=for-the-badge&logo=supabase)](https://supabase.com/)
[![Storage](https://img.shields.io/badge/Cloudinary-Media-blueviolet?style=for-the-badge&logo=cloudinary)](https://cloudinary.com/)
[![License](https://img.shields.io/badge/License-Non--Commercial-red?style=for-the-badge)](LICENSE)

**MyLibrary** is an advanced, high-performance, and feature-rich Library Management System built with Flask and Supabase. Designed for academic environments, it simplifies checking out books, handling returns, collecting fines, and managing waiting lists through a seamless combination of dynamic QR code verification, Gmail OAuth2 integrations, and automated scheduling.

---

## 🏛️ System Architecture

The following diagram illustrates how users, admins, the Flask server, database engine, and third-party APIs interact:

```mermaid
graph TD
    %% Actors
    Student([🎓 Student / Teacher]) <-->|Web UI| Flask[🐍 Flask Application Engine]
    Admin([🔑 Library Admin / Staff]) <-->|Admin Portal| Flask
    
    %% Flask Sub-Modules
    subgraph Flask_App [Flask Application Engine]
        Flask --> Auth[🔐 Authentication & OTP]
        Flask --> Catalog[🔍 Fuzzy Search Catalog]
        Flask --> Borrows[📖 Borrow & Return Engine]
        Flask --> Queue[⏳ Waitlist & Reservations]
        Flask --> Reporting[📊 Analytics & Reports]
        Flask --> Scheduler[⏰ APScheduler Jobs]
    end

    %% Database & Third Party
    Auth <-->|Verify / Store| Supabase[(🗄️ Supabase PostgreSQL)]
    Catalog <-->|Query| Supabase
    Borrows <-->|Transactions| Supabase
    Queue <-->|Priority Queue| Supabase
    Reporting <-->|SQL Queries| Supabase
    Scheduler <-->|Poll Expirations| Supabase

    Auth -->|Gmail Send| Gmail[📧 Gmail API OAuth2]
    Borrows -->|Send QR Code / Receipts| Gmail
    Borrows -->|Direct Upload| Cloudinary[☁️ Cloudinary Image CDN]
    Queue -->|Waitlist Notification| Gmail
```

---

## ✨ Key Features

### 👤 User & Student Portals
- **Role-Based Borrow Limits:** Enforces customized library limits dynamically (max **3** books for students, max **5** books for teachers).
- **Profile Customization:** Secured, direct-to-cloud profile picture uploads utilizing Cloudinary API.
- **Library Digital Card:** Automatically compiles user data into a virtual card complete with a scan-to-validate QR code.

### 📚 Book Catalog & Advanced Search
- **Fuzzy Search Engine:** Real-time search optimized by `rapidfuzz` across titles, authors, trades/subjects, and semesters.
- **Category Filter:** Structured navigation based on trade (CS, Electrical, Civil, etc.) and semester (1-8).

### 🔄 Transaction Workflow (QR-Based)
- **Tokenized Borrow requests:** Request checkout digitally to generate a temporary `BORROW-XXXX` token and QR code.
- **Counter Checkout Scanning:** Library admins scan the member's QR code to officially issue the book, preventing manual data entry.
- **Collection Deadlines:** Grants a strict collection window (e.g., 10 minutes) before the borrow ticket automatically expires.
- **Race Condition Prevention:** Leverages **Optimistic Locking** at the database layer to prevent double-borrowing of the last available book.
- **Return QR Validation:** Generate return tokens and scan them at the counter for instant returns and automatic database stock updates.

### 💳 Fine Management
- **Automatic Fine Calculation:** Calculates and displays fines dynamically (e.g., ₹5/day overdue) relative to the due date.
- **Ledger Tracking:** Records historical transaction logs and track total fines paid.

### ⏳ Waiting List & Reservations
- **Automated Priority Queues:** Places users in a first-come, first-served queue if a book is out of stock.
- **Stock Notifications:** Notifies next-in-line students via email once a book is checked back in.

### 🛡️ Secure Authentication & Notification
- **OTP Registration:** Verifies email validity at sign-up using secure 6-digit OTPs.
- **Gmail OAuth2 Client:** Custom OAuth2 module sends professional HTML-formatted emails without local SMTP servers.
- **Session Protections:** Implements secure cookie configurations and prevents access to unapproved users.

---

## 🛠️ Tech Stack & Libraries

- **Backend:** Python, Flask, Jinja2 Templates, Gunicorn
- **Database Engine:** Supabase (PostgreSQL)
- **Search System:** RapidFuzz
- **Visual Engines:** QRCode (PIL/Pillow), TailwindCSS-compatible vanilla CSS
- **Scheduler:** APScheduler (Background Scheduler)
- **Integration APIs:** Google API Client (Gmail Send), Cloudinary SDK

---

## 🚀 Getting Started

### 📋 Prerequisites
- **Python 3.10+** installed.
- **PostgreSQL** or a **Supabase** Project.
- **Cloudinary** Account (for hosting book covers and profile photos).
- **Google Cloud Console** credentials (for Gmail API OAuth2 sending).

### 1️⃣ Installation
1. Clone this repository to your local machine:
   ```bash
   git clone https://github.com/bariksabarna/MyLibrary.git
   cd MyLibrary
   ```
2. Create and activate a Python virtual environment:
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows use: venv\Scripts\activate
   ```
3. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```

### 2️⃣ Database Initialization
Execute the SQL instructions defined in `setup.sql` in your Supabase SQL Editor (or local PostgreSQL database console). This creates the necessary tables, default values, primary/foreign key constraints, and performance indexes.

```bash
# To run locally if postgres is installed:
psql -U your_username -d your_database -f setup.sql
```

### 3️⃣ Configuration
Copy the environment variables template and configure the values:
```bash
cp .env.example .env
```
Open `.env` and populate the details:
- **`SECRET_KEY`**: A secure random string for Flask sessions.
- **`SUPABASE_URL`** & **`SUPABASE_KEY`**: Found in your Supabase project settings.
- **Gmail OAuth2 Variables** (`CLIENT_ID`, `CLIENT_SECRET`, `REFRESH_TOKEN`): Set up in your Google Developer Console.
- **Cloudinary Details** (`CLOUD_NAME`, `API_KEY`, `API_SECRET`): Available in your Cloudinary Dashboard.

### 4️⃣ Launch
Run the Flask server:
```bash
python app.py
```
By default, the server runs on `http://127.0.0.1:5000/`.

---

## 📂 Project Structure

```text
├── app.py                  # Main application routing and core logic
├── email_templates.py      # Premium HTML email template configurations
├── gmail_auth.py           # Google API Client OAuth2 handler for Gmail
├── setup.sql               # Database schema definition file
├── requirements.txt        # Production python packages
├── static/                 # Stylesheets, JS, and asset uploads
│   ├── css/
│   │   └── style.css       # Core stylesheets & variables
│   └── js/
└── templates/              # Jinja2 HTML templates
    ├── admin/              # Admin/Librarian pages
    └── *.html              # User-facing pages
```

---

## 📄 License & Terms

Copyright © 2026 Sabarna Barik

This project is open-source for **educational and non-commercial purposes only**.
- Study, learn, and experiment as needed.
- You **must give credit** to the original author (Sabarna Barik) if you adapt parts of this repository.
- Commercial distribution or white-labeling is strictly prohibited. For special permissions, contact [sabarnabarik@gmail.com](mailto:sabarnabarik@gmail.com).
