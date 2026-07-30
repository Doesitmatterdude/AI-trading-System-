# Hermes Crypto Intelligence Platform - Database Schema

## Overview

PostgreSQL is used as the primary data store for all event data, market data,
predictions, and alerts. All tables include `created_at` and `updated_at` timestamps
for full audit trails.

## Schema

### tokens

Stores metadata for all tracked cryptocurrency tokens.

```sql
CREATE TABLE tokens (
    id SERIAL PRIMARY KEY,
    symbol VARCHAR(20) NOT NULL,
    name VARCHAR(100) NOT NULL,
    slug VARCHAR(100) UNIQUE,
    coingecko_id VARCHAR(100),
    is_active BOOLEAN DEFAULT TRUE,
    market_cap_rank INTEGER,
    category VARCHAR(50),
    website_url VARCHAR(500),
    github_url VARCHAR(500),
    twitter_url VARCHAR(500),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_tokens_symbol ON tokens(symbol);
CREATE INDEX idx_tokens_is_active ON tokens(is_active);
```

### events

General event log for all detected events across all categories.

```sql
CREATE TABLE events (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    event_type VARCHAR(50) NOT NULL,
    title VARCHAR(500) NOT NULL,
    description TEXT,
    source VARCHAR(200),
    source_url VARCHAR(1000),
    severity VARCHAR(20) DEFAULT 'medium',
    confidence_score DECIMAL(5,4),
    is_processed BOOLEAN DEFAULT FALSE,
    event_date TIMESTAMP WITH TIME ZONE,
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_events_token_id ON events(token_id);
CREATE INDEX idx_events_event_type ON events(event_type);
CREATE INDEX idx_events_event_date ON events(event_date);
CREATE INDEX idx_events_is_processed ON events(is_processed);
```

### exchange_listings

Tracks new token listings and delistings on exchanges.

```sql
CREATE TABLE exchange_listings (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    exchange VARCHAR(50) NOT NULL,
    trading_pair VARCHAR(20) NOT NULL,
    listing_type VARCHAR(20) NOT NULL DEFAULT 'new',
    listing_date TIMESTAMP WITH TIME ZONE,
    announcement_url VARCHAR(1000),
    is_active BOOLEAN DEFAULT TRUE,
    spot_enabled BOOLEAN DEFAULT TRUE,
    futures_enabled BOOLEAN DEFAULT FALSE,
    leverage_max INTEGER,
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_exchange_listings_token_id ON exchange_listings(token_id);
CREATE INDEX idx_exchange_listings_exchange ON exchange_listings(exchange);
CREATE INDEX idx_exchange_listings_listing_date ON exchange_listings(listing_date);
CREATE UNIQUE INDEX idx_exchange_listings_unique ON exchange_listings(token_id, exchange, trading_pair);
```

### token_unlocks

Tracks scheduled and completed token unlock events.

```sql
CREATE TABLE token_unlocks (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    unlock_date TIMESTAMP WITH TIME ZONE NOT NULL,
    amount DECIMAL(30,8) NOT NULL,
    amount_usd DECIMAL(20,2),
    percentage_of_supply DECIMAL(8,4),
    unlock_type VARCHAR(50),
    beneficiary VARCHAR(200),
    is_completed BOOLEAN DEFAULT FALSE,
    source VARCHAR(200),
    source_url VARCHAR(1000),
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_token_unlocks_token_id ON token_unlocks(token_id);
CREATE INDEX idx_token_unlocks_unlock_date ON token_unlocks(unlock_date);
CREATE INDEX idx_token_unlocks_is_completed ON token_unlocks(is_completed);
```

### token_burns

Tracks token burn events (permanent supply reduction).

```sql
CREATE TABLE token_burns (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    burn_date TIMESTAMP WITH TIME ZONE NOT NULL,
    amount DECIMAL(30,8) NOT NULL,
    amount_usd DECIMAL(20,2),
    percentage_of_supply DECIMAL(8,4),
    burn_type VARCHAR(50),
    transaction_hash VARCHAR(200),
    is_verified BOOLEAN DEFAULT FALSE,
    source VARCHAR(200),
    source_url VARCHAR(1000),
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_token_burns_token_id ON token_burns(token_id);
CREATE INDEX idx_token_burns_burn_date ON token_burns(burn_date);
CREATE INDEX idx_token_burns_is_verified ON token_burns(is_verified);
```

### mainnet_events

Tracks mainnet launches, upgrades, and hard forks.

```sql
CREATE TABLE mainnet_events (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    event_type VARCHAR(50) NOT NULL,
    event_date TIMESTAMP WITH TIME ZONE,
    title VARCHAR(500) NOT NULL,
    description TEXT,
    version VARCHAR(50),
    is_completed BOOLEAN DEFAULT FALSE,
    github_release_url VARCHAR(1000),
    documentation_url VARCHAR(1000),
    source VARCHAR(200),
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_mainnet_events_token_id ON mainnet_events(token_id);
CREATE INDEX idx_mainnet_events_event_type ON mainnet_events(event_type);
CREATE INDEX idx_mainnet_events_event_date ON mainnet_events(event_date);
```

### partnerships

Tracks partnership announcements between projects and organizations.

```sql
CREATE TABLE partnerships (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    partner_name VARCHAR(200) NOT NULL,
    partner_type VARCHAR(50),
    partnership_type VARCHAR(50),
    announcement_date TIMESTAMP WITH TIME ZONE,
    description TEXT,
    announcement_url VARCHAR(1000),
    is_verified BOOLEAN DEFAULT FALSE,
    significance VARCHAR(20) DEFAULT 'medium',
    source VARCHAR(200),
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_partnerships_token_id ON partnerships(token_id);
CREATE INDEX idx_partnerships_announcement_date ON partnerships(announcement_date);
CREATE INDEX idx_partnerships_partner_name ON partnerships(partner_name);
```

### governance

Tracks governance proposals and voting events.

```sql
CREATE TABLE governance (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    proposal_id VARCHAR(100),
    title VARCHAR(500) NOT NULL,
    description TEXT,
    proposal_type VARCHAR(50),
    status VARCHAR(50) DEFAULT 'active',
    voting_start TIMESTAMP WITH TIME ZONE,
    voting_end TIMESTAMP WITH TIME ZONE,
    votes_for DECIMAL(30,8),
    votes_against DECIMAL(30,8),
    quorum_reached BOOLEAN DEFAULT FALSE,
    result VARCHAR(50),
    governance_platform VARCHAR(100),
    proposal_url VARCHAR(1000),
    source VARCHAR(200),
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_governance_token_id ON governance(token_id);
CREATE INDEX idx_governance_status ON governance(status);
CREATE INDEX idx_governance_voting_end ON governance(voting_end);
```

### historical_prices

Stores historical OHLCV price data for all tracked tokens.

```sql
CREATE TABLE historical_prices (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    exchange VARCHAR(50) NOT NULL,
    trading_pair VARCHAR(20) NOT NULL,
    timeframe VARCHAR(10) NOT NULL DEFAULT '1h',
    open_price DECIMAL(20,8) NOT NULL,
    high_price DECIMAL(20,8) NOT NULL,
    low_price DECIMAL(20,8) NOT NULL,
    close_price DECIMAL(20,8) NOT NULL,
    volume DECIMAL(30,8) NOT NULL,
    candle_timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_historical_prices_token_id ON historical_prices(token_id);
CREATE INDEX idx_historical_prices_candle_timestamp ON historical_prices(candle_timestamp);
CREATE INDEX idx_historical_prices_timeframe ON historical_prices(timeframe);
CREATE UNIQUE INDEX idx_historical_prices_unique ON historical_prices(token_id, exchange, trading_pair, timeframe, candle_timestamp);
```

### historical_volumes

Stores aggregated volume data for trend analysis.

```sql
CREATE TABLE historical_volumes (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    exchange VARCHAR(50) NOT NULL,
    trading_pair VARCHAR(20) NOT NULL,
    timeframe VARCHAR(10) NOT NULL DEFAULT '1h',
    volume DECIMAL(30,8) NOT NULL,
    volume_usd DECIMAL(20,2),
    trade_count INTEGER,
    buy_volume DECIMAL(30,8),
    sell_volume DECIMAL(30,8),
    volume_timestamp TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_historical_volumes_token_id ON historical_volumes(token_id);
CREATE INDEX idx_historical_volumes_volume_timestamp ON historical_volumes(volume_timestamp);
CREATE INDEX idx_historical_volumes_timeframe ON historical_volumes(timeframe);
CREATE UNIQUE INDEX idx_historical_volumes_unique ON historical_volumes(token_id, exchange, trading_pair, timeframe, volume_timestamp);
```

### historical_predictions

Stores AI predictions and their outcomes for model evaluation.

```sql
CREATE TABLE historical_predictions (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    prediction_type VARCHAR(50) NOT NULL,
    predicted_direction VARCHAR(10) NOT NULL,
    predicted_magnitude DECIMAL(8,4),
    confidence_score DECIMAL(5,4) NOT NULL,
    time_horizon_hours INTEGER NOT NULL DEFAULT 24,
    reasoning TEXT,
    model_used VARCHAR(100),
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    llm_cost_usd DECIMAL(10,6),
    actual_direction VARCHAR(10),
    actual_magnitude DECIMAL(8,4),
    is_correct BOOLEAN,
    evaluated_at TIMESTAMP WITH TIME ZONE,
    similar_historical_events JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_historical_predictions_token_id ON historical_predictions(token_id);
CREATE INDEX idx_historical_predictions_event_id ON historical_predictions(event_id);
CREATE INDEX idx_historical_predictions_prediction_type ON historical_predictions(prediction_type);
CREATE INDEX idx_historical_predictions_is_correct ON historical_predictions(is_correct);
CREATE INDEX idx_historical_predictions_created_at ON historical_predictions(created_at);
```

### alerts

Stores all alerts sent to users and their status.

```sql
CREATE TABLE alerts (
    id SERIAL PRIMARY KEY,
    token_id INTEGER REFERENCES tokens(id) ON DELETE CASCADE,
    event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    prediction_id INTEGER REFERENCES historical_predictions(id) ON DELETE SET NULL,
    alert_type VARCHAR(50) NOT NULL,
    channel VARCHAR(20) NOT NULL DEFAULT 'telegram',
    title VARCHAR(500) NOT NULL,
    message TEXT NOT NULL,
    severity VARCHAR(20) DEFAULT 'medium',
    confidence_score DECIMAL(5,4),
    is_sent BOOLEAN DEFAULT FALSE,
    sent_at TIMESTAMP WITH TIME ZONE,
    is_read BOOLEAN DEFAULT FALSE,
    read_at TIMESTAMP WITH TIME ZONE,
    user_action VARCHAR(50),
    user_action_at TIMESTAMP WITH TIME ZONE,
    telegram_message_id BIGINT,
    raw_data JSONB,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_alerts_token_id ON alerts(token_id);
CREATE INDEX idx_alerts_event_id ON alerts(event_id);
CREATE INDEX idx_alerts_alert_type ON alerts(alert_type);
CREATE INDEX idx_alerts_is_sent ON alerts(is_sent);
CREATE INDEX idx_alerts_severity ON alerts(severity);
CREATE INDEX idx_alerts_created_at ON alerts(created_at);
```

## Automatic Timestamp Updates

Use a trigger function to automatically update the `updated_at` column:

```sql
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply to all tables
CREATE TRIGGER update_tokens_updated_at BEFORE UPDATE ON tokens
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_events_updated_at BEFORE UPDATE ON events
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_exchange_listings_updated_at BEFORE UPDATE ON exchange_listings
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_token_unlocks_updated_at BEFORE UPDATE ON token_unlocks
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_token_burns_updated_at BEFORE UPDATE ON token_burns
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_mainnet_events_updated_at BEFORE UPDATE ON mainnet_events
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_partnerships_updated_at BEFORE UPDATE ON partnerships
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_governance_updated_at BEFORE UPDATE ON governance
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_historical_prices_updated_at BEFORE UPDATE ON historical_prices
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_historical_volumes_updated_at BEFORE UPDATE ON historical_volumes
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_historical_predictions_updated_at BEFORE UPDATE ON historical_predictions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_alerts_updated_at BEFORE UPDATE ON alerts
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
```

## Entity Relationship Summary

```
tokens (1) ──── (N) events
tokens (1) ──── (N) exchange_listings
tokens (1) ──── (N) token_unlocks
tokens (1) ──── (N) token_burns
tokens (1) ──── (N) mainnet_events
tokens (1) ──── (N) partnerships
tokens (1) ──── (N) governance
tokens (1) ──── (N) historical_prices
tokens (1) ──── (N) historical_volumes
tokens (1) ──── (N) historical_predictions
tokens (1) ──── (N) alerts
events (1) ──── (N) historical_predictions
events (1) ──── (N) alerts
historical_predictions (1) ──── (N) alerts
```

## Notes

- All IDs use `SERIAL` (auto-incrementing integers) for simplicity in MVP
- `JSONB` columns store raw API responses for debugging and reprocessing
- `DECIMAL` types are used for financial data to avoid floating-point issues
- Indexes are designed for the most common query patterns
- Foreign keys use `ON DELETE CASCADE` for token-dependent data and `ON DELETE SET NULL` for optional references
- The `tokens` table is the central entity linking all other tables
