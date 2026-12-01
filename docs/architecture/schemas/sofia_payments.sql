-- =============================================================================
-- SOFIA PAYMENTS — esquema de diseño (Fase 1). PostgreSQL 17.
-- En la Fase 2 se convierte en migraciones Alembic; este archivo es la referencia del diseño.
-- Reglas: importes NUMERIC(12,2) + moneda; estados con CHECK; solo inserción en auditoría.
-- =============================================================================

CREATE TABLE payment_providers (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code        text NOT NULL UNIQUE CHECK (code IN ('mercadopago')),
    name        text NOT NULL,
    is_active   boolean NOT NULL DEFAULT true
);

CREATE TABLE payment_accounts (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id      uuid NOT NULL REFERENCES payment_providers(id),
    environment      text NOT NULL CHECK (environment IN ('test', 'prod')),
    label            text NOT NULL,
    credentials_ref  text NOT NULL,          -- nombre del secreto en /etc/sofia/payments.env; nunca el valor
    is_default       boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX payment_accounts_one_default
    ON payment_accounts (provider_id, environment) WHERE is_default;

CREATE TABLE consumer_apps (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code                text NOT NULL UNIQUE,              -- hazte, gateway, erp_checkout
    api_key_id          text NOT NULL UNIQUE,              -- clave "spk_<api_key_id>_<secreto>"
    api_key_hash        text NOT NULL,                     -- SHA-256 del secreto (aleatorio de 256 bits)
    webhook_url         text NOT NULL,
    webhook_secret_ref  text NOT NULL,
    allowed_return_hosts text[] NOT NULL,                  -- p. ej. {hazte.app}
    scopes              text[] NOT NULL DEFAULT '{orders:write}',
    is_active           boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE payment_orders (
    id                  text PRIMARY KEY,                  -- po_<ulid>
    consumer_app_id     uuid NOT NULL REFERENCES consumer_apps(id),
    consumer_order_ref  text NOT NULL,
    idempotency_key     text NOT NULL,
    request_sha256      text NOT NULL,                     -- para detectar la misma clave con otro cuerpo (409)
    product_code        text NOT NULL,
    organization_ref    text NOT NULL,
    customer_ref        text,
    concept             text NOT NULL,
    currency            char(3) NOT NULL CHECK (currency IN ('PEN')),
    amount              numeric(12,2) NOT NULL CHECK (amount > 0),
    amount_refunded     numeric(12,2) NOT NULL DEFAULT 0 CHECK (amount_refunded >= 0 AND amount_refunded <= amount),
    status              text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','approved','rejected','cancelled','refunded','disputed')),
    payment_account_id  uuid NOT NULL REFERENCES payment_accounts(id),
    return_url          text NOT NULL,
    correlation_id      text,
    last_checked_at     timestamptz,                       -- última consulta de respaldo a Mercado Pago
    expires_at          timestamptz NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (consumer_app_id, consumer_order_ref),
    UNIQUE (consumer_app_id, idempotency_key)
);
CREATE INDEX payment_orders_status ON payment_orders (status, expires_at);

CREATE TABLE payment_attempts (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_order_id        text NOT NULL REFERENCES payment_orders(id),
    seq                     integer NOT NULL,
    external_reference      text NOT NULL UNIQUE,         -- <payment_order_id>-<seq>, enviado a Mercado Pago
    provider_preference_id  text,
    checkout_url            text,
    expires_at              timestamptz NOT NULL,
    created_at              timestamptz NOT NULL DEFAULT now(),
    UNIQUE (payment_order_id, seq)
);

CREATE TABLE transactions (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_order_id     text NOT NULL REFERENCES payment_orders(id),
    payment_attempt_id   uuid REFERENCES payment_attempts(id),
    provider_payment_id  text NOT NULL UNIQUE,             -- idempotencia frente a Mercado Pago
    status               text NOT NULL
                         CHECK (status IN ('pending','approved','rejected','cancelled','refunded','disputed')),
    provider_status      text NOT NULL,                    -- valor original (approved, in_process, charged_back…)
    status_detail        text,
    amount               numeric(12,2) NOT NULL,
    amount_refunded      numeric(12,2) NOT NULL DEFAULT 0,
    currency             char(3) NOT NULL,
    fee_amount           numeric(12,2),
    net_amount           numeric(12,2),
    payment_method       text,
    payer_email          text,
    approved_at          timestamptz,
    raw_snapshot         jsonb NOT NULL,                   -- respuesta de la API sin datos de tarjeta
    verified_at          timestamptz NOT NULL,             -- cuándo se consultó la API oficial
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX transactions_order ON transactions (payment_order_id);

CREATE TABLE refunds (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    transaction_id      uuid NOT NULL REFERENCES transactions(id),
    idempotency_key     text NOT NULL UNIQUE,
    provider_refund_id  text UNIQUE,
    amount              numeric(12,2) NOT NULL CHECK (amount > 0),
    status              text NOT NULL DEFAULT 'requested' CHECK (status IN ('requested','approved','rejected')),
    reason              text NOT NULL,
    requested_by        text NOT NULL,                     -- usuario interno o consumer_app
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE webhook_events (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id      uuid NOT NULL REFERENCES payment_providers(id),
    request_id       text NOT NULL,                        -- x-request-id
    topic            text,
    resource_id      text,                                 -- data.id
    signature_valid  boolean NOT NULL,
    payload_sha256   text NOT NULL,
    received_at      timestamptz NOT NULL DEFAULT now(),
    processed_at     timestamptz,
    result           text,                                 -- applied, ignored_duplicate, unknown_reference, error
    UNIQUE (provider_id, request_id)
);

-- Outbox: trabajos internos (verificar pagos, conciliar) y eventos hacia productos.
CREATE TABLE outbox (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind             text NOT NULL CHECK (kind IN ('verify_payment','notify_consumer','check_order')),
    payment_order_id text REFERENCES payment_orders(id),
    payload          jsonb NOT NULL,
    status           text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed')),
    attempts         integer NOT NULL DEFAULT 0,
    next_attempt_at  timestamptz NOT NULL DEFAULT now(),
    last_error       text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    done_at          timestamptz
);
CREATE INDEX outbox_due ON outbox (next_attempt_at) WHERE status = 'pending';
-- El procesador toma trabajos con: SELECT … WHERE status='pending' AND next_attempt_at<=now()
--                                   ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 20;

CREATE TABLE payment_events (
    id                text PRIMARY KEY,                    -- evt_<ulid>, el event_id que recibe el consumidor
    payment_order_id  text NOT NULL REFERENCES payment_orders(id),
    type              text NOT NULL,
    data              jsonb NOT NULL,
    occurred_at       timestamptz NOT NULL DEFAULT now(),
    delivered_at      timestamptz
);

CREATE TABLE reconciliation_records (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_line_id  text NOT NULL UNIQUE,
    transaction_id    uuid REFERENCES transactions(id),
    settlement_date   date NOT NULL,
    gross             numeric(12,2) NOT NULL,
    fee               numeric(12,2) NOT NULL,
    net               numeric(12,2) NOT NULL,
    result            text NOT NULL CHECK (result IN ('matched','missing_local','missing_provider','amount_mismatch')),
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit_logs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor       text NOT NULL,
    action      text NOT NULL,
    entity      text NOT NULL,
    entity_id   text NOT NULL,
    before      jsonb,
    after       jsonb,
    ip          inet,
    created_at  timestamptz NOT NULL DEFAULT now()
);
-- Solo inserción: el rol de la aplicación no tiene UPDATE ni DELETE sobre audit_logs.
-- REVOKE UPDATE, DELETE ON audit_logs FROM payments_app;
