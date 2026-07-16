-- ===========================================================================
-- MyLibrary Database Schema Setup (PostgreSQL)
-- ===========================================================================
-- This file contains the schema definition for MyLibrary's database.
-- Target Database: PostgreSQL (Supabase compatible)
-- Requirement: Ensure gen_random_uuid() is available (PostgreSQL 13+ or extension 'pgcrypto').
-- ===========================================================================

-- Enable UUID extension if not already available
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ---------------------------------------------------------------------------
-- 1. USERS TABLE
-- Stores credentials, role information, profile metadata, and verification state.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.users (
    id                UUID NOT NULL DEFAULT gen_random_uuid(),
    name              VARCHAR NOT NULL,
    email             VARCHAR NOT NULL UNIQUE,
    password_hash     VARCHAR NOT NULL,
    role              VARCHAR DEFAULT 'user'::character varying, -- 'user' or 'admin'
    user_type         VARCHAR,                                   -- 'student' or 'teacher'
    year              VARCHAR,                                   -- Academic year (for students)
    trade             VARCHAR,                                   -- Trade/department/subject branch
    reg_number        VARCHAR,                                   -- Registration/Roll number
    profile_image_url TEXT,                                      -- Cloudinary profile image link
    is_verified       BOOLEAN DEFAULT FALSE,                     -- Email verified via OTP
    is_approved       BOOLEAN DEFAULT FALSE,                     -- Account approved by Admin
    is_active         BOOLEAN DEFAULT TRUE,                      -- Active status (deactivation check)
    is_blacklisted    BOOLEAN DEFAULT FALSE,                     -- Blacklist indicator
    blacklist_reason  TEXT,                                      -- Reasoning if user is blacklisted
    created_at        TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    CONSTRAINT users_pkey PRIMARY KEY (id)
);

-- ---------------------------------------------------------------------------
-- 2. BOOKS TABLE
-- Catalog of books available in the library, tracking quantities, trade, and semester.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.books (
    id                 UUID NOT NULL DEFAULT gen_random_uuid(),
    title              VARCHAR NOT NULL,
    author             VARCHAR,
    description        TEXT,
    cover_url          TEXT,                                      -- Book cover image URL
    total_quantity     INTEGER DEFAULT 1,                         -- Total copies owned
    available_quantity INTEGER DEFAULT 1,                         -- Available copies for checkout
    trade              VARCHAR,                                   -- Trade/department recommended for
    semester           VARCHAR,                                   -- Recommended semester (1-8, etc.)
    created_at         TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    CONSTRAINT books_pkey PRIMARY KEY (id)
);

-- ---------------------------------------------------------------------------
-- 3. OTP STORE TABLE
-- Temporary store for email verification and password reset OTPs.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.otp_store (
    id         UUID NOT NULL DEFAULT gen_random_uuid(),
    email      VARCHAR NOT NULL,
    otp        VARCHAR NOT NULL,
    purpose    VARCHAR NOT NULL,                                  -- 'register' or 'forgot_password'
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,

    CONSTRAINT otp_store_pkey PRIMARY KEY (id)
);

-- ---------------------------------------------------------------------------
-- 4. BORROWS TABLE
-- Tracks issues, checkouts, returns, pending token exchanges, and late fines.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.borrows (
    id                  UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id             UUID,
    book_id             UUID,
    token               VARCHAR NOT NULL UNIQUE,                  -- Issue token (e.g., BORROW-XXXXXX)
    return_token        VARCHAR,                                  -- Return validation token (e.g., RETURN-XXXXXX)
    status              VARCHAR DEFAULT 'approved_pending_issue'::character varying, 
                                                                  -- 'approved_pending_issue', 'issued', 'return_pending', 'returned', 'cancelled', 'expired'
    borrow_date         TIMESTAMP WITH TIME ZONE,
    due_date            TIMESTAMP WITH TIME ZONE,
    return_date         TIMESTAMP WITH TIME ZONE,
    fine                NUMERIC DEFAULT 0,                        -- Fine accumulated/paid
    issued_type         VARCHAR DEFAULT 'digital'::character varying, -- 'digital' or physical checkout
    approved_at         TIMESTAMP WITH TIME ZONE,
    collection_deadline TIMESTAMP WITH TIME ZONE,                 -- Expiry deadline for counter issue (e.g., 10 mins)
    qr_scanned          BOOLEAN DEFAULT FALSE,                    -- True once counter scanning validates token
    created_at          TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    CONSTRAINT borrows_pkey PRIMARY KEY (id),
    CONSTRAINT borrows_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE,
    CONSTRAINT borrows_book_id_fkey FOREIGN KEY (book_id) REFERENCES public.books(id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- 5. RESERVATIONS (QUEUE) TABLE
-- Waiting list for out-of-stock books, maintaining user position.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.reservations (
    id         UUID NOT NULL DEFAULT gen_random_uuid(),
    user_id    UUID,
    book_id    UUID,
    position   INTEGER,                                           -- Waitlist position (1, 2, 3...)
    status     VARCHAR DEFAULT 'waiting'::character varying,      -- 'waiting', 'notified', 'cancelled', 'completed'
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),

    CONSTRAINT reservations_pkey PRIMARY KEY (id),
    CONSTRAINT reservations_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE,
    CONSTRAINT reservations_book_id_fkey FOREIGN KEY (book_id) REFERENCES public.books(id) ON DELETE CASCADE
);
