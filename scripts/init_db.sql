-- Khởi tạo TimescaleDB Extension
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

-- ====================================================================
-- 1. BẢNG DỮ LIỆU TICK THỜI GIAN THỰC (MARKET TICKS)
-- ====================================================================
CREATE TABLE IF NOT EXISTS market_ticks (
    time TIMESTAMPTZ NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    bid NUMERIC(18, 8) NOT NULL,
    ask NUMERIC(18, 8) NOT NULL,
    bid_volume NUMERIC(18, 8) DEFAULT 0,
    ask_volume NUMERIC(18, 8) DEFAULT 0,
    source VARCHAR(20) NOT NULL -- 'binance', 'bybit', 'mt5_xau', etc.
);

-- Chuyển đổi thành Hypertable của TimescaleDB (partition theo 1 ngày)
SELECT create_hypertable(
    'market_ticks',
    by_range('time', INTERVAL '1 day'),
    if_not_exists => TRUE
);

-- Tạo Index tổng hợp tối ưu truy vấn theo Symbol & Thời gian
CREATE INDEX IF NOT EXISTS idx_market_ticks_symbol_time 
    ON market_ticks (symbol, time DESC);

-- ====================================================================
-- 2. BẢNG NẾN ĐA KHUNG THỜI GIAN (OHLCV CANDLES)
-- ====================================================================
CREATE TABLE IF NOT EXISTS ohlcv_candles (
    time TIMESTAMPTZ NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    timeframe VARCHAR(10) NOT NULL, -- '1m', '5m', '15m', '1h', '4h', '1d'
    open NUMERIC(18, 8) NOT NULL,
    high NUMERIC(18, 8) NOT NULL,
    low NUMERIC(18, 8) NOT NULL,
    close NUMERIC(18, 8) NOT NULL,
    volume NUMERIC(24, 8) NOT NULL DEFAULT 0,
    quote_volume NUMERIC(24, 8) DEFAULT 0,
    trades_count INTEGER DEFAULT 0,
    source VARCHAR(20) NOT NULL,
    PRIMARY KEY (time, symbol, timeframe)
);

-- Chuyển đổi thành Hypertable (partition theo 7 ngày)
SELECT create_hypertable(
    'ohlcv_candles',
    by_range('time', INTERVAL '7 days'),
    if_not_exists => TRUE
);

-- Tạo Index phục vụ truy vấn chiến lược định lượng
CREATE INDEX IF NOT EXISTS idx_ohlcv_symbol_tf_time 
    ON ohlcv_candles (symbol, timeframe, time DESC);

-- ====================================================================
-- 3. BẢNG LƯU TRỮ LỊCH SỬ TIN TỨC KINH TẾ (ECONOMIC NEWS EVENTS)
-- ====================================================================
CREATE TABLE IF NOT EXISTS economic_news_events (
    id SERIAL PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    country VARCHAR(10) NOT NULL,
    date TIMESTAMPTZ NOT NULL,
    impact VARCHAR(20) NOT NULL, -- 'High', 'Medium', 'Low', 'Holiday'
    forecast VARCHAR(50),
    previous VARCHAR(50),
    actual VARCHAR(50),
    source VARCHAR(50) DEFAULT 'forexfactory',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_news_title_date UNIQUE (title, country, date)
);

CREATE INDEX IF NOT EXISTS idx_news_date_impact 
    ON economic_news_events (date, impact);
