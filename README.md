# CampusFind — Campus Lost & Found Management System

A complete university Lost & Found Management System built with **Python Flask**, **SQLite**, **Bootstrap 5**, **Bootstrap Icons**, **HTML5/CSS3/JavaScript**, and **Google Gemini API** smart matching.

## Key Features



- **Student Authentication & Session Security**: Registration, `scrypt`-salted password hashing, CSRF token validation, and role-protected administrator routes.
- **First-Run Administrator Setup**: Automatic one-time `/admin/setup` route to initialize the campus administrator account (locks automatically once created, with optional `ADMIN_PASSCODE` enforcement).
- **Lost & Found Reporting with Image Uploads**: Dedicated reporting forms with file-type/size validation (PNG, JPG, JPEG, GIF, WEBP up to 5 MB) and live client-side image previews.
- **Catalog Search & Filtering**: Filter campus items by keyword, report type (`lost` / `found`), category, campus building, and resolution status.
- **Google Gemini AI Smart Matching**: Compares item descriptions, categories, campus locations, and dates using the `google-genai` SDK (`gemini-4-hydrogen` default) to produce ranked confidence scores (`0–100%`) and clear explanations. **Claims are never auto-approved.**
- **Claim Management & Admin Verification**: Students submit ownership proof and identifying marks; administrators verify and approve/reject releases from the protected Admin Console.
- **Automatic SQLite Initialization**: `campus_lost_found.db` and all tables (`users`, `items`, `claims`, `ai_matches`) are created automatically on startup with sample campus items ready for testing.

## Project Structure

```text
.
├── app.py                     # Main Flask application & routes
├── requirements.txt           # Python dependencies
├── .env.example               # Environment variable template
├── services/
│   ├── __init__.py
│   ├── db_service.py          # SQLite schema, password hashing, CRUD, stats
│   └── ai_matcher.py          # Google Gemini API smart matching service
├── templates/
│   ├── base.html              # Bootstrap 5 shared layout & navigation
│   ├── index.html             # Homepage
│   ├── register.html          # Student Registration
│   ├── login.html             # Student / Admin Login
│   ├── admin_setup.html       # First-run Administrator initialization
│   ├── dashboard.html         # Student Dashboard
│   ├── report_lost.html       # Report Lost Item
│   ├── report_found.html      # Report Found Item
│   ├── search.html            # Search Lost & Found Items
│   ├── item_detail.html       # Item Detail, Claim Form & AI Matches
│   ├── my_reports.html        # My Reports & AI Match Scanner
│   ├── claims.html            # Claim Management
│   ├── admin_dashboard.html   # Protected Admin Dashboard
│   └── error.html             # 403 / 404 / 500 error page
└── static/
    ├── css/style.css          # University Navy, White & Light Grey theme
    ├── js/app.js              # Validation, previews & Gemini AJAX matching
    └── uploads/               # Uploaded item photos
```

## Windows Setup & Running Instructions

1. **Create and activate a Python virtual environment** (Python 3.10+ recommended):
   ```bat
   python -m venv venv
   venv\Scripts\activate
   ```

2. **Install dependencies**:
   ```bat
   pip install -r requirements.txt
   ```

3. **Configure environment variables**:
   Copy `.env.example` to `.env` and set your Gemini API key and secret key:
   ```bat
   copy .env.example .env
   ```
   Edit `.env`:
   ```env
   GEMINI_API_KEY="your_actual_gemini_api_key"
   GEMINI_MODEL="gemini-4-hydrogen"
   FLASK_SECRET_KEY="replace_with_a_long_random_secret"
   ADMIN_PASSCODE=""
   ```

4. **Run the application**:
   ```bat
   python app.py
   ```
   Open your browser at **http://127.0.0.1:5000**.

## Quick Verification Walkthrough

1. Visit **http://127.0.0.1:5000** to inspect live campus stats and sample Lost & Found items.
2. Click **Sign In** -> **Initialize Admin Account** (`/admin/setup`) to create your administrator account, then sign out.
3. Click **Student Register** (`/register`) to create a student account and open the **Student Dashboard**.
4. Submit a Lost or Found item (`/report/lost` or `/report/found`) with an image upload.
5. Open **My Reports** and click **Find AI Matches** to run Google Gemini similarity scoring against open campus reports.
6. Submit an ownership claim on a Found item (`/claims`) and sign back in as Admin (`/admin`) to verify and approve or reject the claim.
