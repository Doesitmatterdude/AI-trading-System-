# Stage 2.5: Historical Research Engine - Architecture Document

**Version:** 1.0.0
**Author:** Yantrix Labs Engineering
**Date:** 2025
**Status:** Planning / Pre-Implementation

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Database Schema](#2-database-schema)
3. [ER Diagram](#3-er-diagram)
4. [Folder Structure](#4-folder-structure)
5. [Plugin Design](#5-plugin-design)
6. [Backfill Strategy](#6-backfill-strategy)
7. [Validation Strategy](#7-validation-strategy)
8. [Feature Engineering Plan](#8-feature-engineering-plan)
9. [Search Engine Design](#9-search-engine-design)
10. [Supported Exchanges](#10-supported-exchanges)
11. [Data Sources](#11-data-sources)
12. [Market Snapshot Specification](#12-market-snapshot-specification)
13. [GitHub Milestones and Development Tasks](#13-github-milestones-and-development-tasks)
14. [Future Compatibility](#14-future-compatibility)

---

## 1. Executive Summary

### Mission

Build the Historical Research Engine for Hermes Crypto Intelligence Platform. This engine
serves as the **proprietary intelligence database** that will power all downstream analytical
capabilities including AI reasoning, backtesting, probability scoring, risk analysis, and
event similarity search.

### Goals

- Collect, validate, index, and enrich every historical crypto market event
- Build a production-grade, enterprise-ready, modular Hermes plugin
- Create a commercially viable dataset for B2B Crypto Intelligence SaaS
- Provide a foundation for Stage 3 (Backtesting) and Stage 4 (AI Decision Engine)

### Core Principles

| Principle | Description |
|-----------|-------------|
| **NO LLM** | Zero LLM calls. No Claude, no GPT, no Gemini, no reasoning models |
| **Deterministic** | Every operation is reproducible deterministic Python |
| **Resumable** | All backfill operations survive interruption and resume automatically |
| **Validated** | Every event cross-checked with multiple independent sources |
| **Immutable History** | Never overwrite historical data; keep full version history |
| **Free Sources** | Use only free APIs and public data sources |

### Scope of Data Collection

The engine collects historical data for the following event categories:

- Exchange Listings and Delistings
- Trading Pair Changes
- Token Unlocks
- Token Burns
- Mainnet Launches and Testnet Launches
- Partnership Announcements
- Governance Events and Protocol Upgrades
- Airdrops and Token Migrations
- Hard Forks
- Security Incidents and Exchange Hacks
- Regulatory Events and ETF News
- Major Ecosystem Announcements

---

## 2. Database Schema

All tables use PostgreSQL with SQLAlchemy 2.0 ORM (Mapped[] style with TimestampMixin).
Every table includes the following mandatory columns:

| Column | Type | Description |
|--------|------|-------------|
| id | UUID | Primary key (uuid4) |
| created_at | TIMESTAMP WITH TIME ZONE | Record creation time |
| updated_at | TIMESTAMP WITH TIME ZONE | Last modification time |
| source | VARCHAR(200) | Data source identifier |
| confidence | NUMERIC(5,4) | Confidence score 0.0000 to 1.0000 |
| validation_status | VARCHAR(30) | One of: pending, validated, conflicting, rejected |

### 2.1 historical_events

The master event table. Every detected event gets a row here regardless of type.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique event identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Origin (e.g. binance_api, coingecko_rss) |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence in accuracy |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_type | VARCHAR(50) | NOT NULL, INDEX | Category (listing, burn, unlock, etc.) |
| token_symbol | VARCHAR(20) | INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| title | VARCHAR(500) | NOT NULL | Event headline |
| description | TEXT | | Detailed description |
| event_date | TIMESTAMPTZ | INDEX | When the event occurred |
| announcement_date | TIMESTAMPTZ | INDEX | When it was announced |
| source_url | VARCHAR(1000) | | Link to original source |
| secondary_source | VARCHAR(200) | | Cross-reference source |
| secondary_source_url | VARCHAR(1000) | | Cross-reference link |
| blockchain | VARCHAR(50) | INDEX | Network (ethereum, solana, etc.) |
| sector | VARCHAR(50) | INDEX | Sector (defi, gaming, ai, l1, l2, etc.) |
| severity | VARCHAR(20) | DEFAULT medium | Impact level |
| tags | JSONB | | Flexible categorization tags |
| raw_data | JSONB | | Full raw payload |
| version | INTEGER | NOT NULL, DEFAULT 1 | Record version for history |
| previous_version_id | UUID | FK(historical_events.id) | Link to prior version |

**Indexes:** event_type, token_symbol, event_date, blockchain, sector, validation_status


### 2.2 historical_listings

Stores every exchange listing event with complete market context.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| exchange | VARCHAR(50) | NOT NULL, INDEX | Exchange name |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| trading_pair | VARCHAR(30) | NOT NULL | Trading pair (e.g. BTC/USDT) |
| announcement_time | TIMESTAMPTZ | INDEX | Official announcement time |
| trading_start | TIMESTAMPTZ | INDEX | Trading opens timestamp |
| market_cap_usd | NUMERIC(20,2) | | Market cap at listing |
| fdv_usd | NUMERIC(20,2) | | Fully diluted valuation |
| circulating_supply | NUMERIC(30,8) | | Circulating supply at listing |
| opening_price | NUMERIC(20,8) | | First trade price |
| highest_price | NUMERIC(20,8) | | All-time high in first period |
| lowest_price | NUMERIC(20,8) | | All-time low in first period |
| closing_price_15m | NUMERIC(20,8) | | Price after 15 minutes |
| closing_price_30m | NUMERIC(20,8) | | Price after 30 minutes |
| closing_price_1h | NUMERIC(20,8) | | Price after 1 hour |
| closing_price_4h | NUMERIC(20,8) | | Price after 4 hours |
| closing_price_24h | NUMERIC(20,8) | | Price after 24 hours |
| closing_price_7d | NUMERIC(20,8) | | Price after 7 days |
| closing_price_30d | NUMERIC(20,8) | | Price after 30 days |
| closing_price_90d | NUMERIC(20,8) | | Price after 90 days |
| trading_volume_24h | NUMERIC(30,2) | | 24h volume in USD |
| maximum_drawdown | NUMERIC(8,4) | | Max percentage drop |
| maximum_rally | NUMERIC(8,4) | | Max percentage gain |
| spot_enabled | BOOLEAN | DEFAULT true | Spot trading available |
| futures_enabled | BOOLEAN | DEFAULT false | Futures trading available |
| leverage_max | INTEGER | | Maximum leverage |
| raw_data | JSONB | | Full raw payload |

**Indexes:** exchange, token_symbol, announcement_time, trading_start
**Unique Constraint:** (exchange, token_symbol, trading_pair, trading_start)


### 2.3 historical_delistings

Tracks token removals from exchanges.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| exchange | VARCHAR(50) | NOT NULL, INDEX | Exchange name |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| trading_pair | VARCHAR(30) | NOT NULL | Trading pair |
| announcement_time | TIMESTAMPTZ | INDEX | Official announcement |
| delisting_time | TIMESTAMPTZ | INDEX | When trading stops |
| reason | VARCHAR(200) | | Stated reason |
| price_at_announcement | NUMERIC(20,8) | | Price when announced |
| price_at_delisting | NUMERIC(20,8) | | Price at removal |
| price_change_pct | NUMERIC(8,4) | | Price change percentage |
| volume_change_pct | NUMERIC(8,4) | | Volume change percentage |
| was_spot | BOOLEAN | DEFAULT true | Was spot trading |
| was_futures | BOOLEAN | DEFAULT false | Was futures trading |
| raw_data | JSONB | | Full raw payload |

**Indexes:** exchange, token_symbol, delisting_time
**Unique Constraint:** (exchange, token_symbol, trading_pair, delisting_time)


### 2.4 historical_unlocks

Token unlock/vesting events with investor categorization.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| unlock_date | TIMESTAMPTZ | NOT NULL, INDEX | Scheduled unlock time |
| unlock_amount | NUMERIC(30,8) | NOT NULL | Number of tokens |
| unlock_amount_usd | NUMERIC(20,2) | | USD value at unlock |
| unlock_percentage | NUMERIC(8,4) | NOT NULL | Percentage of total supply |
| investor_type | VARCHAR(50) | NOT NULL, INDEX | Category of beneficiary |
| investor_name | VARCHAR(200) | | Specific investor/fund |
| is_vc | BOOLEAN | DEFAULT false | VC allocation |
| is_foundation | BOOLEAN | DEFAULT false | Foundation allocation |
| is_team | BOOLEAN | DEFAULT false | Team allocation |
| is_community | BOOLEAN | DEFAULT false | Community allocation |
| is_treasury | BOOLEAN | DEFAULT false | Treasury allocation |
| price_before_7d | NUMERIC(20,8) | | Price 7 days before |
| price_before_1d | NUMERIC(20,8) | | Price 1 day before |
| price_at_unlock | NUMERIC(20,8) | | Price at unlock time |
| price_after_1d | NUMERIC(20,8) | | Price 1 day after |
| price_after_7d | NUMERIC(20,8) | | Price 7 days after |
| price_after_30d | NUMERIC(20,8) | | Price 30 days after |
| total_supply | NUMERIC(30,8) | | Total token supply |
| circulating_before | NUMERIC(30,8) | | Circulating before unlock |
| circulating_after | NUMERIC(30,8) | | Circulating after unlock |
| vesting_schedule_id | VARCHAR(100) | | Reference to vesting schedule |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, unlock_date, investor_type
**Unique Constraint:** (token_symbol, unlock_date, investor_type, unlock_amount)


### 2.5 historical_burns

Token burn events tracking permanent supply reduction.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| burn_date | TIMESTAMPTZ | NOT NULL, INDEX | When burn occurred |
| burn_amount | NUMERIC(30,8) | NOT NULL | Tokens burned |
| burn_amount_usd | NUMERIC(20,2) | | USD value at burn |
| burn_percentage | NUMERIC(8,4) | NOT NULL | Percentage of total supply |
| supply_reduction_pct | NUMERIC(8,4) | | Reduction vs circulating |
| burn_type | VARCHAR(50) | INDEX | manual, automatic, scheduled |
| transaction_hash | VARCHAR(200) | UNIQUE | On-chain tx hash |
| block_number | BIGINT | | Block where burn occurred |
| price_before | NUMERIC(20,8) | | Price before burn |
| price_after_1h | NUMERIC(20,8) | | Price 1 hour after |
| price_after_24h | NUMERIC(20,8) | | Price 24 hours after |
| price_after_7d | NUMERIC(20,8) | | Price 7 days after |
| price_impact_pct | NUMERIC(8,4) | | Immediate price change |
| total_supply_before | NUMERIC(30,8) | | Supply before burn |
| total_supply_after | NUMERIC(30,8) | | Supply after burn |
| cumulative_burned | NUMERIC(30,8) | | Total burned to date |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, burn_date, burn_type
**Unique Constraint:** (token_symbol, transaction_hash)


### 2.6 historical_mainnets

Mainnet launches, testnet launches, upgrades, and hard forks.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| launch_type | VARCHAR(50) | NOT NULL, INDEX | mainnet, testnet, upgrade, hardfork |
| launch_date | TIMESTAMPTZ | NOT NULL, INDEX | When it launched |
| network_name | VARCHAR(100) | NOT NULL | Network identifier |
| gas_token | VARCHAR(20) | | Native gas token |
| tps_claimed | INTEGER | | Claimed TPS |
| tps_actual | INTEGER | | Measured TPS |
| validator_count | INTEGER | | Number of validators |
| consensus_mechanism | VARCHAR(50) | | PoS, PoW, DPoS, etc. |
| evm_compatible | BOOLEAN | DEFAULT false | EVM compatibility |
| version | VARCHAR(50) | | Software version |
| github_release_url | VARCHAR(1000) | | GitHub release link |
| documentation_url | VARCHAR(1000) | | Docs link |
| price_before_7d | NUMERIC(20,8) | | Price 7 days before |
| price_at_launch | NUMERIC(20,8) | | Price at launch |
| price_after_7d | NUMERIC(20,8) | | Price 7 days after |
| price_after_30d | NUMERIC(20,8) | | Price 30 days after |
| price_impact_pct | NUMERIC(8,4) | | Price change percentage |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, launch_date, launch_type
**Unique Constraint:** (token_symbol, network_name, launch_date)


### 2.7 historical_partnerships

Partnership announcements between projects and organizations.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| partner_name | VARCHAR(200) | NOT NULL, INDEX | Partner organization |
| partner_industry | VARCHAR(100) | INDEX | Partner sector/industry |
| partnership_type | VARCHAR(50) | INDEX | integration, collaboration, investment |
| announcement_date | TIMESTAMPTZ | NOT NULL, INDEX | Announcement time |
| description | TEXT | | Partnership details |
| announcement_url | VARCHAR(1000) | | Official announcement link |
| expected_impact | VARCHAR(20) | | high, medium, low |
| price_before | NUMERIC(20,8) | | Price before announcement |
| price_after_1h | NUMERIC(20,8) | | Price 1 hour after |
| price_after_24h | NUMERIC(20,8) | | Price 24 hours after |
| price_after_7d | NUMERIC(20,8) | | Price 7 days after |
| price_change_pct | NUMERIC(8,4) | | Price change percentage |
| partner_market_cap | NUMERIC(20,2) | | Partner market cap if crypto |
| is_verified | BOOLEAN | DEFAULT false | Verified by second source |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, partner_name, announcement_date, partner_industry
**Unique Constraint:** (token_symbol, partner_name, announcement_date)


### 2.8 historical_governance

Governance proposals, votes, and protocol upgrades.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| token_name | VARCHAR(200) | | Full token name |
| proposal_id | VARCHAR(100) | | On-chain proposal ID |
| proposal_type | VARCHAR(50) | INDEX | parameter_change, treasury, upgrade |
| title | VARCHAR(500) | NOT NULL | Proposal title |
| description | TEXT | | Proposal description |
| proposer | VARCHAR(200) | | Address or name |
| voting_start | TIMESTAMPTZ | | Vote start time |
| voting_end | TIMESTAMPTZ | INDEX | Vote end time |
| votes_for | NUMERIC(30,8) | | Votes in favor |
| votes_against | NUMERIC(30,8) | | Votes against |
| votes_abstain | NUMERIC(30,8) | | Abstentions |
| quorum_required | NUMERIC(30,8) | | Quorum threshold |
| quorum_reached | BOOLEAN | DEFAULT false | Whether quorum met |
| result | VARCHAR(50) | INDEX | passed, failed, cancelled |
| execution_date | TIMESTAMPTZ | | When executed on-chain |
| governance_platform | VARCHAR(100) | | Snapshot, Tally, on-chain |
| proposal_url | VARCHAR(1000) | | Link to proposal |
| price_at_proposal | NUMERIC(20,8) | | Price at proposal creation |
| price_at_execution | NUMERIC(20,8) | | Price at execution |
| price_change_pct | NUMERIC(8,4) | | Price change percentage |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, proposal_type, voting_end, result
**Unique Constraint:** (token_symbol, governance_platform, proposal_id)


### 2.9 historical_price_snapshots

Point-in-time price captures for tokens around events.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Related event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| exchange | VARCHAR(50) | NOT NULL | Exchange source |
| trading_pair | VARCHAR(30) | NOT NULL | Trading pair |
| snapshot_time | TIMESTAMPTZ | NOT NULL, INDEX | Capture time |
| open_price | NUMERIC(20,8) | NOT NULL | Open |
| high_price | NUMERIC(20,8) | NOT NULL | High |
| low_price | NUMERIC(20,8) | NOT NULL | Low |
| close_price | NUMERIC(20,8) | NOT NULL | Close |
| volume | NUMERIC(30,8) | NOT NULL | Volume |
| volume_usd | NUMERIC(20,2) | | Volume in USD |
| timeframe | VARCHAR(10) | NOT NULL, DEFAULT 1h | Candle timeframe |
| vwap | NUMERIC(20,8) | | Volume-weighted avg price |
| trade_count | INTEGER | | Number of trades |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, snapshot_time, exchange
**Unique Constraint:** (token_symbol, exchange, trading_pair, timeframe, snapshot_time)


### 2.10 historical_volume_snapshots

Volume data snapshots for market analysis.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Related event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| exchange | VARCHAR(50) | NOT NULL, INDEX | Exchange |
| trading_pair | VARCHAR(30) | NOT NULL | Trading pair |
| snapshot_time | TIMESTAMPTZ | NOT NULL, INDEX | Capture time |
| volume_24h | NUMERIC(30,8) | NOT NULL | 24h volume |
| volume_24h_usd | NUMERIC(20,2) | | 24h volume in USD |
| volume_change_pct | NUMERIC(8,4) | | vs previous 24h |
| buy_volume | NUMERIC(30,8) | | Buy-side volume |
| sell_volume | NUMERIC(30,8) | | Sell-side volume |
| buy_sell_ratio | NUMERIC(8,4) | | Buy/Sell ratio |
| trade_count_24h | INTEGER | | Trades in 24h |
| avg_trade_size | NUMERIC(20,8) | | Average trade size |
| large_trade_count | INTEGER | | Trades > $100k |
| raw_data | JSONB | | Full raw payload |

**Indexes:** token_symbol, snapshot_time, exchange
**Unique Constraint:** (token_symbol, exchange, trading_pair, snapshot_time)


### 2.11 historical_market_snapshots

Global market context captured with every event.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 0.5000 | Confidence score |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT pending | Validation state |
| event_id | UUID | FK(historical_events.id), INDEX | Related event |
| snapshot_time | TIMESTAMPTZ | NOT NULL, INDEX | Capture time |
| btc_price | NUMERIC(20,2) | NOT NULL | Bitcoin price USD |
| eth_price | NUMERIC(20,2) | NOT NULL | Ethereum price USD |
| total_market_cap | NUMERIC(20,2) | NOT NULL | Total crypto market cap |
| btc_dominance | NUMERIC(6,2) | NOT NULL | BTC dominance percentage |
| fear_greed_index | INTEGER | | Fear & Greed Index (0-100) |
| funding_rate_btc | NUMERIC(10,6) | | BTC perpetual funding rate |
| funding_rate_eth | NUMERIC(10,6) | | ETH perpetual funding rate |
| open_interest_total | NUMERIC(20,2) | | Total open interest USD |
| stablecoin_market_cap | NUMERIC(20,2) | | Total stablecoin market cap |
| average_funding_rate | NUMERIC(10,6) | | Average across top 20 |
| volatility_index | NUMERIC(8,4) | | Market volatility index |
| total_volume_24h | NUMERIC(20,2) | | 24h total market volume |
| btc_trend | VARCHAR(10) | NOT NULL | bullish, bearish, neutral |
| eth_trend | VARCHAR(10) | NOT NULL | bullish, bearish, neutral |
| altcoin_trend | VARCHAR(10) | NOT NULL | bullish, bearish, neutral |
| raw_data | JSONB | | Full raw payload |

**Indexes:** snapshot_time, event_id
**Unique Constraint:** (event_id, snapshot_time)


### 2.12 historical_event_features

Pre-computed deterministic features for ML and analysis.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL, DEFAULT computed | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 1.0000 | Always 1.0 (computed) |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT validated | Always validated |
| event_id | UUID | FK(historical_events.id), UNIQUE, INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| days_since_launch | INTEGER | | Days since token launch |
| market_cap_category | VARCHAR(20) | INDEX | micro, small, mid, large, mega |
| fdv_ratio | NUMERIC(8,4) | | FDV / Market Cap ratio |
| liquidity_score | NUMERIC(8,4) | | Volume / Market Cap |
| exchange_tier | INTEGER | | 1=top, 2=mid, 3=small |
| exchange_count | INTEGER | | Number of exchanges listed |
| btc_trend_at_event | VARCHAR(10) | INDEX | bullish, bearish, neutral |
| eth_trend_at_event | VARCHAR(10) | | bullish, bearish, neutral |
| altcoin_trend_at_event | VARCHAR(10) | | bullish, bearish, neutral |
| volume_change_7d | NUMERIC(8,4) | | 7d volume change pct |
| volume_change_30d | NUMERIC(8,4) | | 30d volume change pct |
| volatility_7d | NUMERIC(8,4) | | 7-day volatility |
| volatility_30d | NUMERIC(8,4) | | 30-day volatility |
| event_type_encoded | INTEGER | | Numeric event type code |
| sector_encoded | INTEGER | | Numeric sector code |
| blockchain_encoded | INTEGER | | Numeric blockchain code |
| community_score | NUMERIC(8,4) | | Social/community metric |
| developer_activity | NUMERIC(8,4) | | GitHub commits/activity |
| token_age_days | INTEGER | | Days since first listing |
| price_change_7d_before | NUMERIC(8,4) | | 7d price change before event |
| price_change_30d_before | NUMERIC(8,4) | | 30d price change before event |
| market_cap_rank | INTEGER | | CMC/CG rank at event |
| holder_count | INTEGER | | Approximate holder count |
| feature_vector | JSONB | | Full feature vector as JSON |

**Indexes:** event_id (UNIQUE), token_symbol, market_cap_category, btc_trend_at_event


### 2.13 historical_event_labels

Outcome labels for supervised learning in Stage 4.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL, DEFAULT computed | Data source |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 1.0000 | Always 1.0 (computed) |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT validated | Always validated |
| event_id | UUID | FK(historical_events.id), UNIQUE, INDEX | Parent event |
| token_symbol | VARCHAR(20) | NOT NULL, INDEX | Token ticker |
| price_change_1h | NUMERIC(8,4) | | 1h price change pct |
| price_change_4h | NUMERIC(8,4) | | 4h price change pct |
| price_change_24h | NUMERIC(8,4) | | 24h price change pct |
| price_change_7d | NUMERIC(8,4) | | 7d price change pct |
| price_change_30d | NUMERIC(8,4) | | 30d price change pct |
| max_gain_24h | NUMERIC(8,4) | | Max gain in 24h |
| max_loss_24h | NUMERIC(8,4) | | Max loss in 24h |
| max_gain_7d | NUMERIC(8,4) | | Max gain in 7d |
| max_loss_7d | NUMERIC(8,4) | | Max loss in 7d |
| volume_change_24h | NUMERIC(8,4) | | Volume change 24h |
| volume_change_7d | NUMERIC(8,4) | | Volume change 7d |
| direction_1h | VARCHAR(10) | | up, down, flat |
| direction_24h | VARCHAR(10) | INDEX | up, down, flat |
| direction_7d | VARCHAR(10) | INDEX | up, down, flat |
| magnitude_category | VARCHAR(20) | INDEX | minimal, moderate, significant, extreme |
| is_profitable_24h | BOOLEAN | INDEX | >2% gain in 24h |
| is_profitable_7d | BOOLEAN | INDEX | >5% gain in 7d |
| risk_reward_ratio | NUMERIC(8,4) | | max_gain / max_loss |
| sharpe_proxy_7d | NUMERIC(8,4) | | Return / volatility proxy |

**Indexes:** event_id (UNIQUE), token_symbol, direction_24h, direction_7d, magnitude_category


### 2.14 historical_backfill_status

Tracks progress of historical data backfill operations.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| id | UUID | PK, DEFAULT uuid4 | Unique identifier |
| created_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Record creation |
| updated_at | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Last update |
| source | VARCHAR(200) | NOT NULL | Data source being backfilled |
| confidence | NUMERIC(5,4) | NOT NULL, DEFAULT 1.0000 | Always 1.0 (meta) |
| validation_status | VARCHAR(30) | NOT NULL, DEFAULT validated | Always validated |
| task_name | VARCHAR(200) | NOT NULL, UNIQUE | Backfill task identifier |
| exchange | VARCHAR(50) | INDEX | Exchange (if applicable) |
| data_type | VARCHAR(50) | NOT NULL, INDEX | listings, burns, unlocks, etc. |
| status | VARCHAR(30) | NOT NULL, INDEX | pending, running, completed, failed, paused |
| start_date | TIMESTAMPTZ | NOT NULL | Backfill range start |
| end_date | TIMESTAMPTZ | NOT NULL | Backfill range end |
| current_cursor | TIMESTAMPTZ | | Current position in range |
| last_processed_id | VARCHAR(200) | | Last successfully processed ID |
| records_processed | BIGINT | DEFAULT 0 | Total records processed |
| records_inserted | BIGINT | DEFAULT 0 | New records inserted |
| records_updated | BIGINT | DEFAULT 0 | Records updated |
| records_skipped | BIGINT | DEFAULT 0 | Duplicates skipped |
| records_failed | BIGINT | DEFAULT 0 | Failed records |
| error_log | JSONB | | Recent errors |
| started_at | TIMESTAMPTZ | | Task start time |
| completed_at | TIMESTAMPTZ | | Task completion time |
| estimated_total | BIGINT | | Estimated total records |
| progress_pct | NUMERIC(5,2) | | Completion percentage |
| retry_count | INTEGER | DEFAULT 0 | Number of retries |
| max_retries | INTEGER | DEFAULT 3 | Maximum retries |
| batch_size | INTEGER | DEFAULT 100 | Records per batch |
| rate_limit_remaining | INTEGER | | API rate limit remaining |
| next_allowed_request | TIMESTAMPTZ | | Rate limit cooldown |
| metadata | JSONB | | Additional task metadata |

**Indexes:** task_name (UNIQUE), status, data_type, exchange


---

## 3. ER Diagram

```mermaid
erDiagram
    historical_events {
        UUID id PK
        TIMESTAMPTZ created_at
        TIMESTAMPTZ updated_at
        VARCHAR source
        NUMERIC confidence
        VARCHAR validation_status
        VARCHAR event_type
        VARCHAR token_symbol
        VARCHAR title
        TIMESTAMPTZ event_date
        VARCHAR blockchain
        VARCHAR sector
        INTEGER version
        UUID previous_version_id FK
    }

    historical_listings {
        UUID id PK
        UUID event_id FK
        VARCHAR exchange
        VARCHAR token_symbol
        VARCHAR trading_pair
        TIMESTAMPTZ announcement_time
        TIMESTAMPTZ trading_start
        NUMERIC opening_price
        NUMERIC highest_price
        NUMERIC lowest_price
        NUMERIC market_cap_usd
        NUMERIC fdv_usd
        NUMERIC maximum_drawdown
        NUMERIC maximum_rally
    }

    historical_delistings {
        UUID id PK
        UUID event_id FK
        VARCHAR exchange
        VARCHAR token_symbol
        VARCHAR trading_pair
        TIMESTAMPTZ delisting_time
        VARCHAR reason
        NUMERIC price_change_pct
    }

    historical_unlocks {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        TIMESTAMPTZ unlock_date
        NUMERIC unlock_amount
        NUMERIC unlock_percentage
        VARCHAR investor_type
        BOOLEAN is_vc
        BOOLEAN is_team
        BOOLEAN is_foundation
    }

    historical_burns {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        TIMESTAMPTZ burn_date
        NUMERIC burn_amount
        NUMERIC burn_percentage
        NUMERIC supply_reduction_pct
        NUMERIC price_impact_pct
    }

    historical_mainnets {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        VARCHAR launch_type
        TIMESTAMPTZ launch_date
        VARCHAR network_name
        VARCHAR gas_token
        INTEGER tps_claimed
        INTEGER validator_count
    }

    historical_partnerships {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        VARCHAR partner_name
        VARCHAR partner_industry
        TIMESTAMPTZ announcement_date
        VARCHAR expected_impact
        NUMERIC price_change_pct
    }

    historical_governance {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        VARCHAR proposal_id
        VARCHAR proposal_type
        VARCHAR title
        VARCHAR result
        TIMESTAMPTZ voting_end
    }

    historical_price_snapshots {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        VARCHAR exchange
        TIMESTAMPTZ snapshot_time
        NUMERIC open_price
        NUMERIC high_price
        NUMERIC low_price
        NUMERIC close_price
        NUMERIC volume
    }

    historical_volume_snapshots {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        VARCHAR exchange
        TIMESTAMPTZ snapshot_time
        NUMERIC volume_24h
        NUMERIC buy_volume
        NUMERIC sell_volume
    }

    historical_market_snapshots {
        UUID id PK
        UUID event_id FK
        TIMESTAMPTZ snapshot_time
        NUMERIC btc_price
        NUMERIC eth_price
        NUMERIC total_market_cap
        NUMERIC btc_dominance
        INTEGER fear_greed_index
        NUMERIC open_interest_total
        VARCHAR btc_trend
        VARCHAR eth_trend
        VARCHAR altcoin_trend
    }

    historical_event_features {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        INTEGER days_since_launch
        VARCHAR market_cap_category
        NUMERIC fdv_ratio
        NUMERIC liquidity_score
        INTEGER exchange_tier
        NUMERIC volatility_7d
        VARCHAR btc_trend_at_event
    }

    historical_event_labels {
        UUID id PK
        UUID event_id FK
        VARCHAR token_symbol
        NUMERIC price_change_24h
        NUMERIC price_change_7d
        VARCHAR direction_24h
        VARCHAR magnitude_category
        BOOLEAN is_profitable_24h
        BOOLEAN is_profitable_7d
    }

    historical_backfill_status {
        UUID id PK
        VARCHAR task_name
        VARCHAR exchange
        VARCHAR data_type
        VARCHAR status
        TIMESTAMPTZ current_cursor
        BIGINT records_processed
        NUMERIC progress_pct
    }

    historical_events ||--o{ historical_listings : "has"
    historical_events ||--o{ historical_delistings : "has"
    historical_events ||--o{ historical_unlocks : "has"
    historical_events ||--o{ historical_burns : "has"
    historical_events ||--o{ historical_mainnets : "has"
    historical_events ||--o{ historical_partnerships : "has"
    historical_events ||--o{ historical_governance : "has"
    historical_events ||--o{ historical_price_snapshots : "captures"
    historical_events ||--o{ historical_volume_snapshots : "captures"
    historical_events ||--o{ historical_market_snapshots : "captures"
    historical_events ||--o| historical_event_features : "computed"
    historical_events ||--o| historical_event_labels : "labeled"
    historical_events ||--o| historical_events : "version_chain"
```

### Relationship Summary

| Parent Table | Child Table | Cardinality | FK Column |
|-------------|-------------|-------------|-----------|
| historical_events | historical_listings | 1:N | event_id |
| historical_events | historical_delistings | 1:N | event_id |
| historical_events | historical_unlocks | 1:N | event_id |
| historical_events | historical_burns | 1:N | event_id |
| historical_events | historical_mainnets | 1:N | event_id |
| historical_events | historical_partnerships | 1:N | event_id |
| historical_events | historical_governance | 1:N | event_id |
| historical_events | historical_price_snapshots | 1:N | event_id |
| historical_events | historical_volume_snapshots | 1:N | event_id |
| historical_events | historical_market_snapshots | 1:N | event_id |
| historical_events | historical_event_features | 1:1 | event_id |
| historical_events | historical_event_labels | 1:1 | event_id |
| historical_events | historical_events | 1:1 | previous_version_id |

---

## 4. Folder Structure

```
src/hermes/plugins/research_engine/
|-- __init__.py                  # ResearchEnginePlugin class
|-- config.py                    # Pydantic-settings config (HERMES_RESEARCH_ prefix)
|-- models/
|   |-- __init__.py
|   |-- base.py                  # Shared base dataclasses and enums
|   |-- events.py                # HistoricalEvent dataclass
|   |-- listings.py              # ListingEvent, DelistingEvent dataclasses
|   |-- unlocks.py               # UnlockEvent dataclass
|   |-- burns.py                 # BurnEvent dataclass
|   |-- mainnets.py              # MainnetEvent dataclass
|   |-- partnerships.py          # PartnershipEvent dataclass
|   |-- governance.py            # GovernanceEvent dataclass
|   |-- market_snapshot.py       # MarketSnapshot dataclass
|   |-- features.py              # EventFeatures dataclass
|   |-- labels.py                # EventLabels dataclass
|-- orm/
|   |-- __init__.py
|   |-- base.py                  # ResearchBase + ResearchTimestampMixin
|   |-- historical_events.py     # HistoricalEventModel ORM
|   |-- historical_listings.py   # HistoricalListingModel ORM
|   |-- historical_delistings.py # HistoricalDelistingModel ORM
|   |-- historical_unlocks.py    # HistoricalUnlockModel ORM
|   |-- historical_burns.py      # HistoricalBurnModel ORM
|   |-- historical_mainnets.py   # HistoricalMainnetModel ORM
|   |-- historical_partnerships.py # HistoricalPartnershipModel ORM
|   |-- historical_governance.py # HistoricalGovernanceModel ORM
|   |-- historical_prices.py     # HistoricalPriceSnapshotModel ORM
|   |-- historical_volumes.py    # HistoricalVolumeSnapshotModel ORM
|   |-- historical_market.py     # HistoricalMarketSnapshotModel ORM
|   |-- historical_features.py   # HistoricalEventFeaturesModel ORM
|   |-- historical_labels.py     # HistoricalEventLabelsModel ORM
|   |-- backfill_status.py       # HistoricalBackfillStatusModel ORM
|-- collectors/
|   |-- __init__.py
|   |-- base.py                  # BaseCollector ABC
|   |-- registry.py              # Collector registry and factory
|   |-- binance.py               # Binance collector
|   |-- bitget.py                # Bitget collector
|   |-- kucoin.py                # KuCoin collector
|   |-- bybit.py                 # Bybit collector
|   |-- okx.py                   # OKX collector
|   |-- gateio.py                # Gate.io collector
|   |-- mexc.py                  # MEXC collector
|   |-- bithumb.py               # Bithumb collector
|   |-- upbit.py                 # Upbit collector
|   |-- coinbase.py              # Coinbase collector
|   |-- kraken.py                # Kraken collector
|   |-- coingecko.py             # CoinGecko collector
|   |-- github_releases.py       # GitHub Releases collector
|   |-- rss_feeds.py             # RSS feed collector (feedparser)
|   |-- web_scraper.py           # BeautifulSoup-based scraper
|   |-- playwright_scraper.py    # Playwright-based dynamic scraper
|-- validators/
|   |-- __init__.py
|   |-- base.py                  # BaseValidator ABC
|   |-- cross_source.py          # Cross-source validation logic
|   |-- confidence.py            # Confidence scoring algorithms
|   |-- deduplication.py         # Duplicate detection and resolution
|   |-- quality.py               # Quality checks (missing fields, outliers)
|   |-- version_manager.py       # Version history management
|-- features/
|   |-- __init__.py
|   |-- base.py                  # BaseFeatureEngine ABC
|   |-- calculator.py            # Main feature computation orchestrator
|   |-- market_features.py       # Market-derived features
|   |-- token_features.py        # Token-specific features
|   |-- event_features.py        # Event-type features
|   |-- temporal_features.py     # Time-based features
|-- search/
|   |-- __init__.py
|   |-- index.py                 # Search index builder and manager
|   |-- query.py                 # Query parser and executor
|   |-- filters.py               # Filter definitions and logic
|   |-- ranking.py               # Result ranking algorithms
|-- backfill/
|   |-- __init__.py
|   |-- engine.py                # Main backfill orchestrator
|   |-- scheduler.py             # Backfill task scheduler
|   |-- progress.py              # Progress tracking and reporting
|   |-- resumption.py            # Automatic resume logic
|   |-- rate_limiter.py          # API rate limiting
|-- market_snapshot/
|   |-- __init__.py
|   |-- engine.py                # Market snapshot capture engine
|   |-- aggregator.py            # Multi-source data aggregation
|   |-- trend_detector.py        # BTC/ETH/Altcoin trend detection
|-- persistence/
|   |-- __init__.py
|   |-- repository.py            # Generic repository pattern
|   |-- event_store.py           # Event persistence logic
|   |-- snapshot_store.py        # Market/price/volume snapshot storage
|   |-- feature_store.py         # Feature and label storage
|-- utils/
|   |-- __init__.py
|   |-- time.py                  # Timezone and timestamp utilities
|   |-- crypto.py                # Crypto-specific helpers
|   |-- rate_limit.py            # Rate limiting utilities
|   |-- retry.py                 # Retry with backoff
|   |-- hashing.py               # Deduplication hashing
```


---

## 5. Plugin Design

### ResearchEnginePlugin

The Research Engine is implemented as a standard Hermes plugin extending `HermesPlugin`.

```python
class ResearchEnginePlugin(HermesPlugin):
    """
    Stage 2.5 Historical Research Engine Plugin.

    Collects, validates, indexes, and enriches every historical
    crypto market event. NO LLM calls - everything is deterministic Python.
    """

    @property
    def name(self) -> str:
        return "research_engine"

    @property
    def version(self) -> str:
        return "2.5.0"

    async def initialize(self) -> None:
        # Initialize database connections
        # Register collectors
        # Initialize validators
        # Set up feature engine
        # Build search index
        # Initialize backfill scheduler
        ...

    async def start(self) -> None:
        # Start backfill scheduler
        # Start real-time collectors
        # Start validation pipeline
        # Start feature computation
        # Start market snapshot engine
        ...

    async def stop(self) -> None:
        # Stop all collectors gracefully
        # Flush pending writes
        # Save backfill progress
        # Close connections
        ...

    async def health_check(self) -> bool:
        # Check DB connectivity
        # Check collector status
        # Check backfill progress
        # Return overall health
        ...
```

### Component Interaction Diagram

```
                    +---------------------------+
                    |  ResearchEnginePlugin     |
                    |  (Orchestrator)           |
                    +---------------------------+
                               |
          +--------------------+--------------------+
          |                    |                    |
          v                    v                    v
+------------------+  +------------------+  +------------------+
|   Collectors     |  | Market Snapshot  |  | Backfill Engine  |
|   (11 exchanges  |  | Engine           |  | (Resumable)      |
|   + 5 sources)   |  |                  |  |                  |
+--------+---------+  +--------+---------+  +--------+---------+
         |                     |                     |
         v                     v                     v
+------------------------------------------------------------------+
|                     Validation Pipeline                            |
|  (Cross-source, Confidence scoring, Dedup, Quality checks)        |
+------------------------------------------------------------------+
                               |
                               v
+------------------------------------------------------------------+
|                     Persistence Layer                              |
|  (Event Store, Snapshot Store, Feature Store)                      |
+------------------------------------------------------------------+
                               |
          +--------------------+--------------------+
          |                    |                    |
          v                    v                    v
+------------------+  +------------------+  +------------------+
| Feature Engine   |  |  Search Index    |  |  Label Engine    |
| (Deterministic)  |  |  (Fast queries)  |  |  (Outcomes)      |
+------------------+  +------------------+  +------------------+
```

### Plugin Configuration

```python
from pydantic_settings import BaseSettings

class ResearchEngineConfig(BaseSettings):
    """Configuration for the Research Engine plugin."""

    model_config = {"env_prefix": "HERMES_RESEARCH_"}

    # Database
    database_url: str = "postgresql+asyncpg://localhost/hermes"
    pool_size: int = 10
    max_overflow: int = 20

    # Collectors
    enabled_exchanges: list[str] = [
        "binance", "bitget", "kucoin", "bybit", "okx",
        "gateio", "mexc", "bithumb", "upbit", "coinbase", "kraken"
    ]
    collection_interval_seconds: int = 300
    max_concurrent_collectors: int = 5

    # Backfill
    backfill_enabled: bool = True
    backfill_batch_size: int = 100
    backfill_max_retries: int = 3
    backfill_cooldown_seconds: int = 60

    # Rate Limiting
    default_rate_limit: int = 10  # requests per second
    rate_limit_buffer: float = 0.8  # use 80% of limit

    # Validation
    min_confidence_threshold: float = 0.3
    require_secondary_source: bool = False
    max_validation_age_hours: int = 168  # 7 days

    # Features
    feature_computation_enabled: bool = True
    feature_batch_size: int = 50

    # Market Snapshot
    snapshot_interval_seconds: int = 300
    snapshot_on_event: bool = True
```

### Plugin Lifecycle

```
1. INITIALIZE
   |-- Create DB tables (if not exist)
   |-- Load backfill state
   |-- Register all collectors
   |-- Build search index from existing data
   |-- Warm up caches

2. START
   |-- Launch backfill scheduler (background)
   |-- Launch real-time collector loops (background)
   |-- Launch market snapshot timer (background)
   |-- Launch validation queue processor (background)
   |-- Launch feature computation worker (background)

3. RUNNING
   |-- Collectors produce raw events
   |-- Validator pipeline processes events
   |-- Persistence stores validated events
   |-- Feature engine computes features
   |-- Market snapshots captured on schedule + on event
   |-- Search index updated incrementally

4. STOP
   |-- Signal all background tasks to stop
   |-- Wait for in-flight operations to complete
   |-- Persist backfill cursor positions
   |-- Flush write buffers
   |-- Close DB connections
   |-- Report final statistics
```

---

## 6. Backfill Strategy

### Design Principles

1. **Resumable** - Every backfill operation can be interrupted and resumed
2. **Idempotent** - Re-running produces identical results (no duplicates)
3. **Progressive** - Tracks progress with cursor-based pagination
4. **Rate-aware** - Respects API rate limits with adaptive throttling
5. **Prioritized** - Critical data backfilled first

### Architecture

```
+-------------------+     +-----------------+     +------------------+
| Backfill Scheduler| --> | Task Queue      | --> | Worker Pool      |
| (Prioritized)     |     | (Ordered)       |     | (Concurrent)     |
+-------------------+     +-----------------+     +------------------+
                                                          |
                                                          v
                                              +------------------+
                                              | Rate Limiter     |
                                              | (Per-exchange)   |
                                              +------------------+
                                                          |
                                                          v
                                              +------------------+
                                              | Progress Tracker |
                                              | (DB-backed)      |
                                              +------------------+
```

### Resumption Mechanism

```python
# Pseudocode for resumable backfill
async def run_backfill_task(task: BackfillTask):
    # Load last checkpoint
    status = await load_backfill_status(task.task_name)

    if status and status.current_cursor:
        # Resume from last position
        cursor = status.current_cursor
        log.info(f"Resuming {task.task_name} from {cursor}")
    else:
        # Start fresh
        cursor = task.start_date

    while cursor < task.end_date:
        batch = await collector.fetch_batch(
            start=cursor,
            limit=task.batch_size
        )

        for record in batch:
            # Dedup check
            if await is_duplicate(record):
                status.records_skipped += 1
                continue

            # Validate and store
            validated = await validate(record)
            await persist(validated)
            status.records_inserted += 1

        # Update checkpoint
        cursor = batch[-1].timestamp if batch else task.end_date
        status.current_cursor = cursor
        status.records_processed += len(batch)
        await save_backfill_status(status)

        # Rate limit compliance
        await rate_limiter.wait(task.exchange)
```

### Deduplication Strategy

Events are deduplicated using a composite hash:

```python
def compute_event_hash(event: HistoricalEvent) -> str:
    """Compute deterministic hash for deduplication."""
    components = [
        event.event_type,
        event.token_symbol,
        event.event_date.isoformat() if event.event_date else "",
        event.source,
        # Type-specific fields
        getattr(event, "exchange", ""),
        getattr(event, "trading_pair", ""),
    ]
    return hashlib.sha256("|".join(components).encode()).hexdigest()
```

### Priority Order

| Priority | Data Type | Reason |
|----------|-----------|--------|
| 1 | Listings | Highest signal for price action |
| 2 | Delistings | Critical risk events |
| 3 | Market Snapshots | Context for all events |
| 4 | Token Unlocks | Known scheduled events |
| 5 | Token Burns | Supply-changing events |
| 6 | Mainnets | Network upgrades |
| 7 | Partnerships | Price catalysts |
| 8 | Governance | Protocol changes |
| 9 | Price Snapshots | Historical context |
| 10 | Volume Snapshots | Market depth |

### Error Handling

```
Error occurs during backfill
    |
    v
Log error with full context
    |
    v
Increment retry counter
    |
    v
[retry_count < max_retries?]
    |          |
   YES        NO
    |          |
    v          v
Wait with     Mark task as FAILED
exponential   Log final error
backoff       Alert operator
    |
    v
Resume from last checkpoint
```

---

## 7. Validation Strategy

### Multi-Source Verification

Every event passes through a validation pipeline that cross-references data
from multiple independent sources to ensure accuracy.

```
Raw Event (from Collector)
    |
    v
+---------------------+
| Stage 1: Format     |
| - Schema validation  |
| - Type coercion     |
| - Null handling     |
+---------------------+
    |
    v
+---------------------+
| Stage 2: Dedup      |
| - Hash comparison   |
| - Fuzzy matching    |
| - Time window check |
+---------------------+
    |
    v
+---------------------+
| Stage 3: Cross-Ref  |
| - Check 2nd source  |
| - Compare fields    |
| - Score confidence  |
+---------------------+
    |
    v
+---------------------+
| Stage 4: Quality    |
| - Outlier detection |
| - Missing fields    |
| - Timestamp sanity  |
+---------------------+
    |
    v
+---------------------+
| Stage 5: Persist    |
| - Store with status |
| - Version if update |
| - Index for search  |
+---------------------+
```

### Confidence Scoring Algorithm

```python
def compute_confidence(event: HistoricalEvent) -> float:
    """
    Compute confidence score (0.0 to 1.0) based on data quality signals.
    NO LLM - pure deterministic scoring.
    """
    score = 0.0

    # Source reliability (0.0 - 0.3)
    source_scores = {
        "official_api": 0.30,
        "official_rss": 0.25,
        "official_blog": 0.20,
        "ccxt": 0.25,
        "coingecko": 0.20,
        "github": 0.25,
        "web_scrape": 0.15,
        "community": 0.10,
    }
    score += source_scores.get(event.source_category, 0.10)

    # Cross-source verification (0.0 - 0.3)
    if event.secondary_source:
        score += 0.20
        if event.fields_match_secondary >= 0.8:
            score += 0.10
    elif event.source_category == "official_api":
        score += 0.15  # Official APIs self-verify

    # Data completeness (0.0 - 0.2)
    required_fields = get_required_fields(event.event_type)
    filled = sum(1 for f in required_fields if getattr(event, f) is not None)
    completeness = filled / len(required_fields) if required_fields else 0
    score += completeness * 0.20

    # Temporal freshness (0.0 - 0.1)
    age_hours = (now() - event.created_at).total_seconds() / 3600
    if age_hours < 1:
        score += 0.10
    elif age_hours < 24:
        score += 0.07
    elif age_hours < 168:
        score += 0.04
    else:
        score += 0.02

    # Consistency check (0.0 - 0.1)
    if passes_sanity_checks(event):
        score += 0.10

    return min(score, 1.0)
```

### Conflict Resolution Rules

When conflicting data is found across sources:

1. **NEVER overwrite** existing validated data
2. Create a new version with `previous_version_id` pointing to the original
3. Store both values in `raw_data` JSONB field
4. Set `validation_status = "conflicting"`
5. Reduce confidence score proportionally
6. Log the conflict for manual review if critical

### Version History

```
Event v1 (source: binance_api, confidence: 0.85, status: validated)
    |
    +-- Event v2 (source: coingecko, confidence: 0.70, status: conflicting)
            previous_version_id -> v1.id
            raw_data: {
                "conflict_fields": ["trading_start", "market_cap_usd"],
                "source_a_values": {...},
                "source_b_values": {...}
            }
```

### Quality Checks

| Check | Description | Action |
|-------|-------------|--------|
| Duplicate Event | Same hash already exists | Skip, increment counter |
| Missing Timestamp | No event_date | Set status=pending, reduce confidence |
| Missing Price | Price fields null when expected | Mark for backfill |
| Outlier Price | Price >10x deviation from VWAP | Flag for review |
| Future Timestamp | event_date > now() | Accept (scheduled event) |
| Invalid Symbol | Symbol not in known universe | Log warning, store anyway |
| Corrupted Data | JSON parse failure | Reject, log error |
| Stale Data | No update in expected window | Flag for re-collection |

---

## 8. Feature Engineering Plan

### Overview

All features are computed deterministically using pure Python/pandas operations.
**NO LLM is used for feature computation.** Features are stored in the
`historical_event_features` table and recomputed on updates.

### Feature Definitions

#### Market Context Features

| Feature | Formula | Type | Description |
|---------|---------|------|-------------|
| btc_trend | SMA20 vs SMA50 of BTC price | categorical | bullish/bearish/neutral |
| eth_trend | SMA20 vs SMA50 of ETH price | categorical | bullish/bearish/neutral |
| altcoin_trend | Total market cap minus BTC trend | categorical | bullish/bearish/neutral |
| market_phase | Composite of BTC dom + volume + fear/greed | categorical | accumulation/markup/distribution/markdown |
| volatility_7d | StdDev of daily returns over 7 days | float | Market volatility |
| volatility_30d | StdDev of daily returns over 30 days | float | Market volatility |
| volume_change_7d | (vol_now - vol_7d_ago) / vol_7d_ago | float | Volume momentum |
| volume_change_30d | (vol_now - vol_30d_ago) / vol_30d_ago | float | Volume momentum |
| fear_greed_category | Bucketed Fear & Greed Index | categorical | extreme_fear/fear/neutral/greed/extreme_greed |

#### Token-Specific Features

| Feature | Formula | Type | Description |
|---------|---------|------|-------------|
| days_since_launch | (event_date - first_listing_date).days | integer | Token age |
| token_age_days | Same as days_since_launch | integer | Alias |
| market_cap_category | Bucketed by market cap | categorical | micro(<10M)/small(10M-100M)/mid(100M-1B)/large(1B-10B)/mega(>10B) |
| fdv_ratio | FDV / Market Cap | float | Dilution risk |
| liquidity_score | 24h_volume / market_cap | float | Liquidity depth |
| exchange_tier | Tier of primary exchange | integer | 1=Binance/Coinbase, 2=OKX/Bybit, 3=others |
| exchange_count | Number of exchanges listing token | integer | Distribution breadth |
| price_change_7d_before | (price_now - price_7d_ago) / price_7d_ago | float | Pre-event momentum |
| price_change_30d_before | (price_now - price_30d_ago) / price_30d_ago | float | Pre-event trend |
| market_cap_rank | CoinGecko/CMC ranking | integer | Relative size |

#### Event-Type Features

| Feature | Formula | Type | Description |
|---------|---------|------|-------------|
| event_type_encoded | Numeric encoding of event type | integer | Category code |
| sector_encoded | Numeric encoding of sector | integer | Sector code |
| blockchain_encoded | Numeric encoding of blockchain | integer | Chain code |
| is_first_listing | First exchange listing for token | boolean | Novelty signal |
| listing_exchange_tier | Tier of listing exchange | integer | Exchange quality |
| unlock_pct_category | Bucketed unlock percentage | categorical | tiny(<1%)/small(1-5%)/medium(5-15%)/large(15-30%)/massive(>30%) |
| burn_pct_category | Bucketed burn percentage | categorical | Same buckets as unlock |

#### Social/Development Features

| Feature | Formula | Type | Description |
|---------|---------|------|-------------|
| community_score | Normalized follower/engagement metrics | float | Social presence |
| developer_activity | GitHub commits + contributors in 30d | float | Dev engagement |
| github_stars | Repository star count | integer | Project popularity |
| holder_count | Approximate unique holders | integer | Distribution |

### Feature Computation Pipeline

```
Event Persisted
    |
    v
Feature Computation Triggered
    |
    +-- Fetch market context (latest market snapshot)
    |
    +-- Fetch token metadata (from tokens table)
    |
    +-- Fetch historical prices (7d, 30d lookback)
    |
    +-- Compute all features deterministically
    |
    v
Store in historical_event_features
    |
    v
Update search index
```

### Trend Detection Algorithm (NO LLM)

```python
def detect_trend(prices: list[float], short_window: int = 20, long_window: int = 50) -> str:
    """
    Detect trend using SMA crossover. Pure deterministic calculation.
    NO LLM involved.
    """
    if len(prices) < long_window:
        return "neutral"

    sma_short = sum(prices[-short_window:]) / short_window
    sma_long = sum(prices[-long_window:]) / long_window

    if sma_short > sma_long * 1.02:
        return "bullish"
    elif sma_short < sma_long * 0.98:
        return "bearish"
    else:
        return "neutral"
```

### Market Cap Categorization

```python
def categorize_market_cap(market_cap_usd: float) -> str:
    """Deterministic market cap bucketing."""
    if market_cap_usd >= 10_000_000_000:
        return "mega"
    elif market_cap_usd >= 1_000_000_000:
        return "large"
    elif market_cap_usd >= 100_000_000:
        return "mid"
    elif market_cap_usd >= 10_000_000:
        return "small"
    else:
        return "micro"
```


---

## 9. Search Engine Design

### Overview

The search engine provides fast, flexible querying of the historical event database.
It operates as an in-memory index backed by PostgreSQL, supporting complex filters
and compound queries. **NO LLM** is used for query parsing or results ranking.

### Index Architecture

```
+--------------------+
| Query Parser       |  <-- User query (structured or text)
+--------------------+
         |
         v
+--------------------+
| Filter Builder     |  <-- Converts to SQL WHERE clauses
+--------------------+
         |
         v
+--------------------+
| Query Executor     |  <-- Runs against PostgreSQL
+--------------------+
         |
         v
+--------------------+
| Result Ranker      |  <-- Sorts by relevance/recency
+--------------------+
         |
         v
+--------------------+
| Response Formatter |  <-- Structured output
+--------------------+
```

### Supported Query Types

| Query Pattern | SQL Translation | Example |
|--------------|----------------|---------|
| All exchange listings | WHERE event_type = 'listing' AND exchange = ? | "Show all Binance listings" |
| All token burns | WHERE event_type = 'burn' | "Show all token burns" |
| All token unlocks | WHERE event_type = 'unlock' | "Show all unlocks" |
| Sector filter | WHERE sector = ? | "Show all AI sector listings" |
| Market condition | JOIN market_snapshots WHERE btc_trend = ? | "Show listings during bull markets" |
| Performance filter | JOIN labels WHERE price_change_24h > ? | "Show listings with >30% first-day gains" |
| Time range | WHERE event_date BETWEEN ? AND ? | "Show events in Q1 2024" |
| Exchange filter | WHERE exchange = ? | "Show all Bitget listings" |
| Token filter | WHERE token_symbol = ? | "Show all BTC events" |
| Combined | Multiple WHERE conditions | "Show Binance AI listings in bull market with >20% gain" |

### Filter Definitions

```python
@dataclass
class SearchFilter:
    """Structured search filter for historical events."""

    # Event filters
    event_types: list[str] | None = None
    token_symbols: list[str] | None = None
    exchanges: list[str] | None = None
    sectors: list[str] | None = None
    blockchains: list[str] | None = None

    # Time filters
    date_from: datetime | None = None
    date_to: datetime | None = None

    # Market condition filters
    btc_trend: str | None = None  # bullish, bearish, neutral
    eth_trend: str | None = None
    altcoin_trend: str | None = None
    fear_greed_min: int | None = None
    fear_greed_max: int | None = None

    # Performance filters
    min_price_change_24h: float | None = None
    max_price_change_24h: float | None = None
    min_price_change_7d: float | None = None
    max_price_change_7d: float | None = None
    is_profitable_24h: bool | None = None
    is_profitable_7d: bool | None = None

    # Token filters
    market_cap_categories: list[str] | None = None
    min_liquidity_score: float | None = None
    exchange_tiers: list[int] | None = None

    # Validation filters
    min_confidence: float | None = None
    validation_statuses: list[str] | None = None

    # Pagination
    limit: int = 50
    offset: int = 0
    order_by: str = "event_date"
    order_desc: bool = True
```

### Query Optimization

- **Covering indexes** on commonly queried columns (event_type, exchange, token_symbol, event_date)
- **Partial indexes** for active/validated records
- **Composite indexes** for common filter combinations
- **Materialized views** for aggregation queries (daily/weekly summaries)
- **Connection pooling** via SQLAlchemy async session pool

### Result Ranking

Results are ranked by a deterministic scoring function:

```python
def rank_result(event, query_context) -> float:
    """Deterministic result ranking. NO LLM."""
    score = 0.0

    # Recency boost (newer events score higher)
    age_days = (now() - event.event_date).days
    score += max(0, 1.0 - (age_days / 365))

    # Confidence boost
    score += event.confidence * 0.3

    # Relevance boost (exact match on primary filter)
    if event.event_type in query_context.primary_types:
        score += 0.5

    # Market impact boost (if labels available)
    if event.labels and abs(event.labels.price_change_24h) > 0.1:
        score += 0.2

    return score
```

---

## 10. Supported Exchanges

### Exchange Matrix

| # | Exchange | Tier | API Type | Rate Limit | Listing Detection | Delisting Detection | Historical Data |
|---|----------|------|----------|------------|-------------------|---------------------|-----------------|
| 1 | Binance | 1 | REST + WS | 1200/min | RSS + API | RSS + API | CCXT OHLCV |
| 2 | Coinbase | 1 | REST | 10/sec | API + Blog | API + Blog | CCXT OHLCV |
| 3 | Kraken | 1 | REST + WS | 15/sec | API + Blog | API + Blog | CCXT OHLCV |
| 4 | OKX | 2 | REST + WS | 600/5sec | API + Announcements | API + Announcements | CCXT OHLCV |
| 5 | Bybit | 2 | REST + WS | 120/sec | API + Announcements | API + Announcements | CCXT OHLCV |
| 6 | Bitget | 2 | REST + WS | 20/sec | API + Announcements | API + Announcements | CCXT OHLCV |
| 7 | KuCoin | 2 | REST + WS | 1800/min | API + Announcements | API + Announcements | CCXT OHLCV |
| 8 | Gate.io | 2 | REST + WS | 900/sec | API + Announcements | API + Announcements | CCXT OHLCV |
| 9 | MEXC | 3 | REST | 20/sec | API + Announcements | API + Announcements | CCXT OHLCV |
| 10 | Bithumb | 3 | REST | 150/sec | API + Web Scrape | API + Web Scrape | CCXT OHLCV |
| 11 | Upbit | 3 | REST | 30/sec | API + Web Scrape | API + Web Scrape | CCXT OHLCV |

### Exchange-Specific Collection Strategies

**Tier 1 (Binance, Coinbase, Kraken):**
- Primary: Official REST API via CCXT
- Secondary: Official RSS feeds (feedparser)
- Backup: Announcement page scraping (BeautifulSoup)
- Historical: CCXT fetch_ohlcv with pagination

**Tier 2 (OKX, Bybit, Bitget, KuCoin, Gate.io):**
- Primary: Official REST API via CCXT
- Secondary: Announcement page scraping (BeautifulSoup/Playwright)
- Historical: CCXT fetch_ohlcv with pagination

**Tier 3 (MEXC, Bithumb, Upbit):**
- Primary: Official REST API via CCXT
- Secondary: Web scraping (Playwright for dynamic pages)
- Historical: CCXT fetch_ohlcv (limited history)

### Exchange Tier Classification

Tier assignment affects feature engineering and risk scoring:

| Tier | Criteria | Exchanges | Weight in Scoring |
|------|----------|-----------|-------------------|
| 1 | Top 3 by volume, regulatory compliance, longest history | Binance, Coinbase, Kraken | 1.0 |
| 2 | Top 10 by volume, established reputation | OKX, Bybit, Bitget, KuCoin, Gate.io | 0.8 |
| 3 | Regional or specialized exchanges | MEXC, Bithumb, Upbit | 0.6 |

---

## 11. Data Sources

### Priority Order

Data sources are prioritized by reliability and cost (all free):

| Priority | Source | Technology | Data Types | Reliability |
|----------|--------|-----------|------------|-------------|
| 1 | Official Exchange APIs | CCXT (Python) | Listings, prices, volumes, pairs | Highest |
| 2 | Official RSS Feeds | feedparser | Announcements, listings, news | High |
| 3 | Official Announcement Pages | BeautifulSoup | Listings, delistings, updates | High |
| 4 | CCXT Unified API | ccxt (Python) | Historical OHLCV, market data | High |
| 5 | CoinGecko Free API | aiohttp | Market cap, rankings, metadata | Medium-High |
| 6 | GitHub Releases | aiohttp | Mainnet launches, upgrades | High |
| 7 | Project Blogs | BeautifulSoup | Partnerships, roadmap updates | Medium |
| 8 | Dynamic Pages | Playwright | JS-rendered announcements | Medium |
| 9 | Community Feeds | feedparser + aiohttp | Governance, proposals | Medium-Low |

### Source-Specific Implementation

#### CCXT (Primary Market Data)

```python
# Unified exchange interface for all 11 supported exchanges
import ccxt.async_support as ccxt

async def fetch_listings(exchange_id: str) -> list[dict]:
    exchange = getattr(ccxt, exchange_id)()
    markets = await exchange.load_markets()
    # Compare with known markets to detect new listings
    ...
```

#### feedparser (RSS Feeds)

```python
import feedparser

EXCHANGE_RSS_FEEDS = {
    "binance": "https://www.binance.com/en/feed/rss",
    # Additional exchange RSS feeds
}

def parse_announcements(feed_url: str) -> list[dict]:
    feed = feedparser.parse(feed_url)
    return [parse_entry(entry) for entry in feed.entries]
```

#### BeautifulSoup (Static Pages)

```python
from bs4 import BeautifulSoup
import aiohttp

async def scrape_announcements(url: str) -> list[dict]:
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            html = await resp.text()
    soup = BeautifulSoup(html, "html.parser")
    # Exchange-specific parsing logic
    ...
```

#### Playwright (Dynamic Pages)

```python
from playwright.async_api import async_playwright

async def scrape_dynamic_page(url: str) -> list[dict]:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(url)
        await page.wait_for_selector(".announcement-list")
        content = await page.content()
        # Parse rendered HTML
        ...
```

#### CoinGecko (Token Metadata)

```python
COINGECKO_BASE = "https://api.coingecko.com/api/v3"

async def fetch_token_metadata(token_id: str) -> dict:
    url = f"{COINGECKO_BASE}/coins/{token_id}"
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            return await resp.json()
```

### Source Reliability Matrix

| Source | Listing | Delisting | Unlock | Burn | Mainnet | Partnership | Governance |
|--------|---------|-----------|--------|------|---------|-------------|------------|
| Exchange API | Primary | Primary | - | - | - | - | - |
| RSS Feed | Secondary | Secondary | - | - | - | Secondary | - |
| CoinGecko | Verify | Verify | Verify | Verify | - | - | - |
| GitHub | - | - | - | - | Primary | - | - |
| Project Blog | - | - | Secondary | Secondary | Secondary | Primary | Secondary |
| Playwright | Backup | Backup | Primary | - | - | - | Primary |

---

## 12. Market Snapshot Specification

### Purpose

Every time a historical event is recorded, capture the complete market context.
This creates a rich dataset for understanding how market conditions affect event outcomes.

### Snapshot Fields (15 Required)

| # | Field | Source | Type | Unit | Description |
|---|-------|--------|------|------|-------------|
| 1 | btc_price | CCXT/CoinGecko | NUMERIC(20,2) | USD | Current Bitcoin price |
| 2 | eth_price | CCXT/CoinGecko | NUMERIC(20,2) | USD | Current Ethereum price |
| 3 | total_market_cap | CoinGecko | NUMERIC(20,2) | USD | Total crypto market cap |
| 4 | btc_dominance | CoinGecko | NUMERIC(6,2) | % | BTC market cap / total |
| 5 | fear_greed_index | Alternative.me API | INTEGER | 0-100 | Crypto Fear & Greed Index |
| 6 | funding_rate_btc | CCXT (Binance Futures) | NUMERIC(10,6) | rate | BTC perpetual funding rate |
| 7 | funding_rate_eth | CCXT (Binance Futures) | NUMERIC(10,6) | rate | ETH perpetual funding rate |
| 8 | open_interest_total | CCXT (aggregated) | NUMERIC(20,2) | USD | Total futures open interest |
| 9 | stablecoin_market_cap | CoinGecko | NUMERIC(20,2) | USD | USDT+USDC+DAI+BUSD total |
| 10 | average_funding_rate | CCXT (top 20 tokens) | NUMERIC(10,6) | rate | Mean funding across top 20 |
| 11 | volatility_index | Computed | NUMERIC(8,4) | index | 7-day BTC return StdDev |
| 12 | total_volume_24h | CoinGecko | NUMERIC(20,2) | USD | 24h total market volume |
| 13 | btc_trend | Computed (SMA) | VARCHAR(10) | - | bullish/bearish/neutral |
| 14 | eth_trend | Computed (SMA) | VARCHAR(10) | - | bullish/bearish/neutral |
| 15 | altcoin_trend | Computed (SMA) | VARCHAR(10) | - | bullish/bearish/neutral |

### Snapshot Trigger Rules

| Trigger | Condition | Priority |
|---------|-----------|----------|
| Event Detection | Any new event persisted | Immediate |
| Scheduled | Every 5 minutes during active hours | Background |
| Market Move | BTC > 3% change in 1h | Immediate |
| Volume Spike | Total volume > 2x 24h average | Immediate |

### Trend Detection Logic (NO LLM)

```python
def compute_btc_trend(btc_prices_50d: list[float]) -> str:
    """
    Compute BTC trend using dual SMA crossover.
    Deterministic - NO LLM.
    """
    if len(btc_prices_50d) < 50:
        return "neutral"

    sma_20 = sum(btc_prices_50d[-20:]) / 20
    sma_50 = sum(btc_prices_50d) / 50

    pct_diff = (sma_20 - sma_50) / sma_50

    if pct_diff > 0.02:  # SMA20 > SMA50 by 2%
        return "bullish"
    elif pct_diff < -0.02:  # SMA20 < SMA50 by 2%
        return "bearish"
    else:
        return "neutral"


def compute_volatility_index(btc_prices_7d: list[float]) -> float:
    """
    7-day annualized volatility. Pure math.
    """
    if len(btc_prices_7d) < 2:
        return 0.0

    returns = [
        (btc_prices_7d[i] - btc_prices_7d[i-1]) / btc_prices_7d[i-1]
        for i in range(1, len(btc_prices_7d))
    ]

    mean_return = sum(returns) / len(returns)
    variance = sum((r - mean_return) ** 2 for r in returns) / len(returns)
    daily_vol = variance ** 0.5
    annualized = daily_vol * (365 ** 0.5)

    return round(annualized, 4)
```

### Snapshot Storage Pattern

```python
async def capture_market_snapshot(event_id: UUID) -> None:
    """
    Capture complete market snapshot when event is recorded.
    All computations are deterministic.
    """
    # 1. Fetch current prices
    btc_price = await fetch_btc_price()
    eth_price = await fetch_eth_price()

    # 2. Fetch market data
    market_data = await fetch_global_market_data()

    # 3. Fetch derivatives data
    funding_data = await fetch_funding_rates()
    oi_data = await fetch_open_interest()

    # 4. Compute trends (deterministic)
    btc_prices_50d = await fetch_historical_btc(days=50)
    btc_trend = compute_btc_trend(btc_prices_50d)
    eth_trend = compute_eth_trend(await fetch_historical_eth(days=50))
    altcoin_trend = compute_altcoin_trend(market_data)

    # 5. Compute volatility (deterministic)
    btc_prices_7d = btc_prices_50d[-7:]
    volatility = compute_volatility_index(btc_prices_7d)

    # 6. Store snapshot
    snapshot = MarketSnapshot(
        event_id=event_id,
        snapshot_time=datetime.now(UTC),
        btc_price=btc_price,
        eth_price=eth_price,
        total_market_cap=market_data["total_market_cap"],
        btc_dominance=market_data["btc_dominance"],
        fear_greed_index=await fetch_fear_greed(),
        funding_rate_btc=funding_data["btc"],
        funding_rate_eth=funding_data["eth"],
        open_interest_total=oi_data["total"],
        stablecoin_market_cap=market_data["stablecoin_mcap"],
        average_funding_rate=funding_data["average"],
        volatility_index=volatility,
        total_volume_24h=market_data["total_volume"],
        btc_trend=btc_trend,
        eth_trend=eth_trend,
        altcoin_trend=altcoin_trend,
    )
    await persist_snapshot(snapshot)
```


---

## 13. GitHub Milestones and Development Tasks

### Milestone Overview

| # | Milestone | Duration | Dependencies | Deliverables |
|---|-----------|----------|--------------|--------------|
| M1 | Foundation | Week 1-2 | None | ORM models, config, plugin skeleton |
| M2 | Collectors | Week 2-4 | M1 | All 11 exchange collectors + data sources |
| M3 | Validation | Week 3-4 | M1 | Validation pipeline, confidence scoring |
| M4 | Backfill | Week 4-5 | M1, M2 | Resumable backfill engine |
| M5 | Market Snapshot | Week 4-5 | M1, M2 | Market context capture engine |
| M6 | Features | Week 5-6 | M1, M3 | Feature engineering pipeline |
| M7 | Search | Week 5-6 | M1, M3 | Search index and query engine |
| M8 | Labels | Week 6-7 | M1, M6 | Outcome label computation |
| M9 | Integration | Week 7-8 | M1-M8 | End-to-end testing, optimization |

### Milestone 1: Foundation (Week 1-2)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T1.1 | P0 | 2h | Create plugin skeleton (ResearchEnginePlugin) |
| T1.2 | P0 | 4h | Define all 14 ORM models with SQLAlchemy 2.0 |
| T1.3 | P0 | 2h | Create pydantic-settings config class |
| T1.4 | P0 | 2h | Define all dataclass event models |
| T1.5 | P1 | 2h | Create StrEnum types for event categories |
| T1.6 | P1 | 2h | Set up Alembic migration for new tables |
| T1.7 | P1 | 3h | Create repository pattern for persistence |
| T1.8 | P2 | 2h | Unit tests for all models and config |

### Milestone 2: Collectors (Week 2-4)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T2.1 | P0 | 3h | Create BaseCollector ABC with common interface |
| T2.2 | P0 | 4h | Implement Binance collector (API + RSS) |
| T2.3 | P0 | 3h | Implement Coinbase collector (API + Blog) |
| T2.4 | P0 | 3h | Implement Kraken collector (API + Blog) |
| T2.5 | P1 | 3h | Implement OKX collector |
| T2.6 | P1 | 3h | Implement Bybit collector |
| T2.7 | P1 | 3h | Implement Bitget collector |
| T2.8 | P1 | 3h | Implement KuCoin collector |
| T2.9 | P1 | 3h | Implement Gate.io collector |
| T2.10 | P2 | 3h | Implement MEXC collector |
| T2.11 | P2 | 3h | Implement Bithumb collector |
| T2.12 | P2 | 3h | Implement Upbit collector |
| T2.13 | P1 | 4h | Implement CoinGecko collector |
| T2.14 | P1 | 3h | Implement GitHub Releases collector |
| T2.15 | P1 | 4h | Implement RSS feed collector (feedparser) |
| T2.16 | P2 | 4h | Implement BeautifulSoup web scraper |
| T2.17 | P2 | 4h | Implement Playwright dynamic scraper |
| T2.18 | P1 | 3h | Create collector registry and factory |
| T2.19 | P2 | 4h | Integration tests for all collectors |

### Milestone 3: Validation (Week 3-4)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T3.1 | P0 | 3h | Create BaseValidator ABC |
| T3.2 | P0 | 4h | Implement cross-source validation |
| T3.3 | P0 | 3h | Implement confidence scoring algorithm |
| T3.4 | P0 | 3h | Implement deduplication (hash-based) |
| T3.5 | P1 | 3h | Implement quality checks (outliers, missing data) |
| T3.6 | P1 | 3h | Implement version history manager |
| T3.7 | P1 | 2h | Implement conflict resolution logic |
| T3.8 | P2 | 3h | Unit tests for all validators |

### Milestone 4: Backfill Engine (Week 4-5)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T4.1 | P0 | 4h | Implement backfill engine orchestrator |
| T4.2 | P0 | 3h | Implement progress tracking (DB-backed) |
| T4.3 | P0 | 3h | Implement automatic resumption logic |
| T4.4 | P0 | 3h | Implement per-exchange rate limiter |
| T4.5 | P1 | 3h | Implement backfill scheduler with priorities |
| T4.6 | P1 | 2h | Implement batch processing with checkpoints |
| T4.7 | P1 | 2h | Implement error handling and retry logic |
| T4.8 | P2 | 3h | Integration tests for backfill |

### Milestone 5: Market Snapshot Engine (Week 4-5)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T5.1 | P0 | 3h | Implement market snapshot capture engine |
| T5.2 | P0 | 3h | Implement multi-source data aggregator |
| T5.3 | P0 | 3h | Implement trend detection (SMA-based) |
| T5.4 | P1 | 2h | Implement volatility computation |
| T5.5 | P1 | 2h | Implement scheduled snapshot timer |
| T5.6 | P1 | 2h | Implement event-triggered snapshots |
| T5.7 | P2 | 2h | Unit tests for snapshot engine |

### Milestone 6: Feature Engineering (Week 5-6)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T6.1 | P0 | 3h | Implement feature computation orchestrator |
| T6.2 | P0 | 3h | Implement market context features |
| T6.3 | P0 | 3h | Implement token-specific features |
| T6.4 | P1 | 3h | Implement event-type features |
| T6.5 | P1 | 2h | Implement temporal features |
| T6.6 | P1 | 3h | Implement social/development features |
| T6.7 | P2 | 3h | Unit tests for all feature computations |

### Milestone 7: Search Engine (Week 5-6)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T7.1 | P0 | 3h | Implement search index builder |
| T7.2 | P0 | 4h | Implement query parser and executor |
| T7.3 | P0 | 3h | Implement filter definitions |
| T7.4 | P1 | 2h | Implement result ranking algorithm |
| T7.5 | P1 | 2h | Implement incremental index updates |
| T7.6 | P2 | 2h | Implement materialized views for aggregations |
| T7.7 | P2 | 3h | Integration tests for search |

### Milestone 8: Label Engine (Week 6-7)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T8.1 | P0 | 3h | Implement label computation engine |
| T8.2 | P0 | 3h | Implement price outcome tracking |
| T8.3 | P1 | 2h | Implement direction classification |
| T8.4 | P1 | 2h | Implement magnitude categorization |
| T8.5 | P1 | 2h | Implement risk/reward computation |
| T8.6 | P2 | 2h | Unit tests for label engine |

### Milestone 9: Integration (Week 7-8)

| Task | Priority | Effort | Description |
|------|----------|--------|-------------|
| T9.1 | P0 | 4h | End-to-end integration testing |
| T9.2 | P0 | 3h | Performance optimization (query plans, indexes) |
| T9.3 | P1 | 2h | Memory profiling and optimization |
| T9.4 | P1 | 2h | Error handling audit |
| T9.5 | P1 | 3h | Documentation and docstrings |
| T9.6 | P2 | 2h | Monitoring and health check endpoints |
| T9.7 | P2 | 2h | Configuration validation and defaults |

### Total Effort Estimate

| Milestone | Tasks | Total Hours | FTE Weeks |
|-----------|-------|-------------|-----------|
| M1: Foundation | 8 | 19h | 0.5 |
| M2: Collectors | 19 | 62h | 1.5 |
| M3: Validation | 8 | 24h | 0.6 |
| M4: Backfill | 8 | 23h | 0.6 |
| M5: Market Snapshot | 7 | 17h | 0.4 |
| M6: Features | 7 | 20h | 0.5 |
| M7: Search | 7 | 19h | 0.5 |
| M8: Labels | 6 | 14h | 0.4 |
| M9: Integration | 7 | 18h | 0.5 |
| **Total** | **77** | **216h** | **5.5** |

---

## 14. Future Compatibility

### Design for Stage 3: Research Engine and Backtesting

Stage 3 will consume the historical database to run backtesting scenarios.
The schema is designed to support this without modifications:

| Stage 3 Requirement | How Stage 2.5 Supports It |
|---------------------|---------------------------|
| Historical event replay | `historical_events` with `event_date` ordering |
| Price data at any point | `historical_price_snapshots` with timeframe coverage |
| Market context at any point | `historical_market_snapshots` linked to events |
| Feature vectors for ML | `historical_event_features` pre-computed |
| Outcome labels for training | `historical_event_labels` pre-computed |
| Similar event search | Search engine with filter combinations |
| Performance metrics | Labels provide direction, magnitude, risk/reward |

**Schema guarantees for Stage 3:**
- All timestamps are timezone-aware (TIMESTAMPTZ)
- All prices stored as NUMERIC with sufficient precision
- All events linkable via `event_id` foreign keys
- Version history preserved (never lose data)
- Feature vectors stored as both individual columns and JSONB array

### Design for Stage 4: AI Decision Engine

Stage 4 will add AI reasoning on top of the deterministic data.
The schema supports this without changes:

| Stage 4 Requirement | How Stage 2.5 Supports It |
|---------------------|---------------------------|
| Training data for ML | Features + Labels tables |
| Similarity search input | Feature vectors in `historical_event_features` |
| Confidence calibration | `confidence` column on every table |
| Explanation context | `raw_data` JSONB preserves full context |
| Real-time features | Feature computation pipeline reusable |
| Risk scoring inputs | Market snapshots + token features |
| Human-in-the-loop | `validation_status` supports manual review |

**Schema guarantees for Stage 4:**
- Feature vectors are ML-ready (numeric, categorical encoded)
- Labels provide supervised learning targets
- Market snapshots provide temporal context for any event
- Confidence scores provide quality signals for training data filtering
- Version history supports model retraining on corrected data

### Forward-Compatible Design Decisions

1. **UUID Primary Keys** - Allow distributed generation without coordination
2. **JSONB raw_data** - Store any future fields without schema migration
3. **Version column** - Support data correction without losing history
4. **Confidence scores** - Enable quality-weighted training in Stage 4
5. **Validation status** - Support human-in-the-loop workflows
6. **Separate features/labels** - Clean separation for ML pipeline
7. **Event-centric design** - Everything links back to events for graph traversal
8. **Temporal indexes** - Efficient time-range queries for backtesting
9. **Source tracking** - Full provenance for audit and retraining
10. **Modular plugin** - Can be deployed independently or as part of full system

### Migration Path

```
Stage 2.5 (Current)           Stage 3                    Stage 4
+------------------+     +------------------+     +------------------+
| Historical DB    | --> | Backtesting      | --> | AI Decision      |
| (14 tables)      |     | Engine           |     | Engine           |
|                  |     |                  |     |                  |
| - Events         |     | + Strategies     |     | + ML Models      |
| - Features       |     | + Simulations    |     | + Predictions    |
| - Labels         |     | + Performance    |     | + Explanations   |
| - Snapshots      |     | + Optimization   |     | + Risk Scores    |
+------------------+     +------------------+     +------------------+
        |                        |                        |
        +------------------------+------------------------+
                                 |
                    Same PostgreSQL Database
                    No Schema Changes Required
```

### B2B SaaS Readiness

The architecture supports commercialization as a B2B Crypto Intelligence SaaS:

| Capability | Implementation |
|-----------|----------------|
| Multi-tenancy | Add `tenant_id` column (future, one migration) |
| API access | Expose search engine via FastAPI |
| Data freshness SLA | Backfill status provides monitoring |
| Custom alerts | Labels + Search enable trigger conditions |
| White-label | Plugin architecture allows custom branding |
| Data export | JSONB storage enables flexible export formats |
| Audit trail | Version history + created_at on all tables |

---

## Appendix A: NO LLM Compliance Checklist

Every component in Stage 2.5 must pass this checklist:

| Component | Uses LLM? | Verification |
|-----------|-----------|--------------|
| Collectors | NO | All parsing via feedparser/BS4/Playwright |
| Database/ORM | NO | SQLAlchemy deterministic queries |
| Validation | NO | Rule-based confidence scoring |
| Feature Engineering | NO | Mathematical/statistical computations |
| Backfill Engine | NO | Cursor-based pagination |
| Search/Indexing | NO | SQL WHERE clauses + ranking function |
| Market Snapshot | NO | API calls + SMA computation |
| Trend Detection | NO | SMA crossover algorithm |
| Deduplication | NO | SHA-256 hash comparison |
| Quality Checks | NO | Statistical outlier detection |
| Version History | NO | Linked list via previous_version_id |
| Label Computation | NO | Price difference calculations |

**Total LLM calls in Stage 2.5: ZERO**

---

## Appendix B: Technology Stack

| Category | Technology | Version | Purpose |
|----------|-----------|---------|---------|
| Language | Python | 3.12 | Core runtime |
| Async | asyncio | stdlib | Concurrency |
| HTTP Client | aiohttp | latest | API requests |
| Exchange API | ccxt | latest | Unified exchange interface |
| RSS Parsing | feedparser | latest | Feed consumption |
| HTML Parsing | beautifulsoup4 | latest | Static page scraping |
| Browser | playwright | latest | Dynamic page rendering |
| Data Processing | pandas | latest | Feature computation |
| ORM | SQLAlchemy | 2.0+ | Database access |
| Database | PostgreSQL | 15+ | Primary storage |
| Config | pydantic-settings | latest | Type-safe configuration |
| Logging | structlog | latest | Structured logging |
| Testing | pytest + pytest-asyncio | latest | Test framework |
| Linting | ruff | latest | Code quality |

---

## Appendix C: Data Quality Metrics

The engine tracks the following quality metrics:

| Metric | Target | Measurement |
|--------|--------|-------------|
| Event completeness | >90% required fields filled | Per-event check |
| Cross-source agreement | >80% field match rate | When 2+ sources available |
| Timestamp accuracy | Within 5 minutes of actual | Compare across sources |
| Price accuracy | Within 0.1% of VWAP | Compare exchange vs CoinGecko |
| Duplicate rate | <1% | Hash collision tracking |
| Backfill coverage | >95% of historical events | Per-exchange audit |
| Feature computation | 100% of events with features | Missing feature alerts |
| Label coverage | >90% of events with labels | Delayed label tracking |

---

*Document End*
*This architecture is designed for production deployment as part of the Hermes Crypto Intelligence Platform.*
*All components are deterministic Python. NO LLM calls are permitted in Stage 2.5.*
