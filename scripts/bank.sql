CREATE SCHEMA IF NOT EXISTS bank;

CREATE TABLE IF NOT EXISTS bank.clients (
    client_id text PRIMARY KEY,
    inn text NOT NULL UNIQUE,
    legal_form text NOT NULL,
    name text NOT NULL,
    registration_date date NOT NULL,
    okved_main text NOT NULL,
    industry text NOT NULL,
    region text NOT NULL,
    annual_revenue bigint NOT NULL,
    monthly_revenue_avg bigint NOT NULL,
    monthly_revenue_3m bigint NOT NULL,
    net_profit_year bigint,
    employees_count integer NOT NULL,
    current_debt_load bigint NOT NULL DEFAULT 0,
    credit_score text NOT NULL,
    has_account_in_bank boolean NOT NULL,
    account_open_date date,
    avg_monthly_turnover bigint,
    has_payroll_project boolean NOT NULL DEFAULT false,
    has_overdue_history boolean NOT NULL DEFAULT false,
    max_overdue_days_12m integer NOT NULL DEFAULT 0,
    has_active_overdue boolean NOT NULL DEFAULT false,
    contact_phone text,
    contact_email text,
    profile_tag text,
    notes text
);

CREATE TABLE IF NOT EXISTS bank.credit_products (
    contract_id text PRIMARY KEY,
    client_id text NOT NULL REFERENCES bank.clients,
    product_code text NOT NULL,
    product_name text NOT NULL,
    contract_date date NOT NULL,
    amount_initial bigint NOT NULL,
    principal_outstanding bigint NOT NULL,
    interest_rate numeric NOT NULL,
    term_months integer NOT NULL,
    months_passed integer NOT NULL,
    next_payment_date date NOT NULL,
    next_payment_amount bigint NOT NULL,
    payment_schedule_type text NOT NULL,
    has_overdue boolean NOT NULL DEFAULT false,
    overdue_days integer NOT NULL DEFAULT 0,
    overdue_amount bigint NOT NULL DEFAULT 0,
    collateral_type text NOT NULL DEFAULT 'none',
    collateral_value bigint,
    is_restructured boolean NOT NULL DEFAULT false,
    restructuring_count integer NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS bank.applications (
    application_id text PRIMARY KEY,
    client_id text NOT NULL REFERENCES bank.clients,
    product_code text NOT NULL,
    amount_requested bigint NOT NULL,
    term_requested_months integer NOT NULL,
    application_date date NOT NULL,
    channel text NOT NULL,
    status text NOT NULL,
    decision_date date,
    decision text,
    decision_reason_category text,
    contract_id text REFERENCES bank.credit_products
);

CREATE TABLE IF NOT EXISTS bank.generation_metadata (
    key text PRIMARY KEY,
    value text
);

CREATE INDEX IF NOT EXISTS idx_clients_legal_form ON bank.clients(legal_form);
CREATE INDEX IF NOT EXISTS idx_clients_credit_score ON bank.clients(credit_score);
CREATE INDEX IF NOT EXISTS idx_clients_okved ON bank.clients(okved_main);
CREATE INDEX IF NOT EXISTS idx_credit_products_client ON bank.credit_products(client_id);
CREATE INDEX IF NOT EXISTS idx_credit_products_product ON bank.credit_products(product_code);
CREATE INDEX IF NOT EXISTS idx_credit_products_overdue ON bank.credit_products(has_overdue);
CREATE INDEX IF NOT EXISTS idx_applications_client ON bank.applications(client_id);
CREATE INDEX IF NOT EXISTS idx_applications_status ON bank.applications(status);
CREATE INDEX IF NOT EXISTS idx_applications_date ON bank.applications(application_date);
