CREATE TABLE IF NOT EXISTS programs (
    id SERIAL PRIMARY KEY,
    program_name VARCHAR(100) NOT NULL,
    faculty VARCHAR(100) NOT NULL,
    admission_requirement TEXT NOT NULL,
    tuition_fee VARCHAR(100) NOT NULL,
    language VARCHAR(50) NOT NULL
);

INSERT INTO programs (program_name, faculty, admission_requirement, tuition_fee, language)
VALUES
('Computer Science', 'Faculty of Science and Technology', 'High school diploma or equivalent, English test, mathematics background, portfolio, and interview.', '120,000 THB per semester', 'English'),
('Business Administration', 'International Business School', 'High school diploma or equivalent, English test, statement of purpose, and interview.', '110,000 THB per semester', 'English'),
('International Relations', 'Faculty of Political Science', 'High school diploma or equivalent, English test, writing exam, and interview.', '115,000 THB per semester', 'English')
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS chat_sessions (
    id SERIAL PRIMARY KEY,
    session_id UUID UNIQUE NOT NULL,
    user_role VARCHAR(30) NOT NULL,
    user_identifier VARCHAR(80),
    title VARCHAR(255),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id SERIAL PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
    role VARCHAR(30) NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_session_created
    ON chat_messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS admin_documents (
    id SERIAL PRIMARY KEY,
    filename VARCHAR(255) NOT NULL,
    uploaded_by VARCHAR(80) DEFAULT 'ADMIN',
    summary TEXT NOT NULL,
    conclusion_table JSONB DEFAULT '{}'::jsonb,
    text_preview TEXT,
    full_text TEXT,
    extraction_method VARCHAR(80),
    detected_language VARCHAR(30),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Advisor-owned subject document knowledge base.
-- Admin PDFs stay in admin_documents. Advisor PDFs are separate and are filtered by advisor_id + subject_code.
CREATE TABLE IF NOT EXISTS advisor_subjects (
    id SERIAL PRIMARY KEY,
    advisor_id VARCHAR(20) NOT NULL,
    subject_code VARCHAR(50) NOT NULL,
    subject_name VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(advisor_id, subject_code)
);

CREATE TABLE IF NOT EXISTS student_subjects (
    id SERIAL PRIMARY KEY,
    student_id VARCHAR(20) NOT NULL,
    advisor_id VARCHAR(20) NOT NULL,
    subject_code VARCHAR(50) NOT NULL,
    subject_name VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(student_id, advisor_id, subject_code)
);

CREATE TABLE IF NOT EXISTS advisor_documents (
    id SERIAL PRIMARY KEY,
    advisor_id VARCHAR(20) NOT NULL,
    subject_code VARCHAR(50) NOT NULL,
    subject_name VARCHAR(255) NOT NULL,
    filename VARCHAR(255) NOT NULL,
    uploaded_by VARCHAR(80) DEFAULT 'ADVISOR',
    summary TEXT NOT NULL,
    conclusion_table JSONB DEFAULT '{}'::jsonb,
    text_preview TEXT,
    full_text TEXT,
    extraction_method VARCHAR(80),
    detected_language VARCHAR(30),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_advisor_documents_owner_subject
    ON advisor_documents(advisor_id, subject_code, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_student_subjects_student_subject
    ON student_subjects(student_id, advisor_id, subject_code);

INSERT INTO advisor_subjects (advisor_id, subject_code, subject_name) VALUES
('A001', 'PFUND', 'Programming Fundamentals'),
('A001', 'BENGL', 'Business English'),
('A001', 'AWRITE', 'Academic Writing'),
('A002', 'CALC', 'Calculus'),
('A002', 'IPOL', 'International Politics'),
('A003', 'MKT', 'Marketing')
ON CONFLICT (advisor_id, subject_code) DO NOTHING;

INSERT INTO student_subjects (student_id, advisor_id, subject_code, subject_name) VALUES
('S001', 'A001', 'PFUND', 'Programming Fundamentals'),
('S001', 'A002', 'CALC', 'Calculus'),
('S002', 'A001', 'BENGL', 'Business English'),
('S002', 'A003', 'MKT', 'Marketing'),
('S003', 'A002', 'IPOL', 'International Politics'),
('S003', 'A001', 'AWRITE', 'Academic Writing')
ON CONFLICT (student_id, advisor_id, subject_code) DO NOTHING;


-- Optional campus/facility knowledge base for questions like "where is cafeteria?"
CREATE TABLE IF NOT EXISTS campus_locations (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) UNIQUE NOT NULL,
    category VARCHAR(100) NOT NULL,
    building VARCHAR(255),
    floor VARCHAR(50),
    location TEXT,
    opening_hours VARCHAR(255),
    notes TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO campus_locations (name, category, building, floor, location, opening_hours, notes) VALUES
('Main Cafeteria', 'Food / Cafeteria', 'Student Center Building', '1st floor', 'Near the main entrance of the Student Center Building', '08:00-17:00 on class days', 'Sample campus data. Replace this with the real university location data.'),
('Library', 'Library', 'Academic Resources Building', '1st-3rd floor', 'Opposite the Student Center Building', '08:30-18:00 on class days', 'Sample campus data. Replace this with real details.')
ON CONFLICT (name) DO NOTHING;
