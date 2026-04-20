CREATE TABLE IF NOT EXISTS biz_regions (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  name VARCHAR(64) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS biz_products (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  product_name VARCHAR(128) NOT NULL,
  category VARCHAR(64) NOT NULL,
  brand VARCHAR(64) NOT NULL,
  price_band VARCHAR(64) NOT NULL
);

CREATE TABLE IF NOT EXISTS biz_customers (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  customer_name VARCHAR(128) NOT NULL,
  tier VARCHAR(32) NOT NULL,
  region_id INTEGER NOT NULL,
  CONSTRAINT fk_customers_region FOREIGN KEY (region_id) REFERENCES biz_regions (id)
);

CREATE TABLE IF NOT EXISTS biz_orders (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  order_no VARCHAR(64) NOT NULL UNIQUE,
  customer_id INTEGER NOT NULL,
  region_id INTEGER NOT NULL,
  order_date DATE NOT NULL,
  order_status VARCHAR(32) NOT NULL,
  channel VARCHAR(32) NOT NULL,
  total_amount DECIMAL(14, 2) NOT NULL,
  created_at DATETIME NOT NULL,
  CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) REFERENCES biz_customers (id),
  CONSTRAINT fk_orders_region FOREIGN KEY (region_id) REFERENCES biz_regions (id)
);

CREATE TABLE IF NOT EXISTS biz_order_items (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  order_id INTEGER NOT NULL,
  product_id INTEGER NOT NULL,
  quantity INTEGER NOT NULL,
  unit_price DECIMAL(14, 2) NOT NULL,
  discount_amount DECIMAL(14, 2) NOT NULL,
  item_amount DECIMAL(14, 2) NOT NULL,
  CONSTRAINT fk_items_order FOREIGN KEY (order_id) REFERENCES biz_orders (id),
  CONSTRAINT fk_items_product FOREIGN KEY (product_id) REFERENCES biz_products (id)
);

CREATE TABLE IF NOT EXISTS agent_sessions (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  session_code VARCHAR(64) NOT NULL UNIQUE,
  user_query TEXT NOT NULL,
  normalized_query TEXT NULL,
  status VARCHAR(32) NOT NULL,
  analysis_plan_json JSON NULL,
  summary_text TEXT NULL,
  created_at DATETIME NOT NULL,
  updated_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_sql_runs (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  session_code VARCHAR(64) NOT NULL,
  step_name VARCHAR(64) NOT NULL,
  sql_text LONGTEXT NOT NULL,
  sql_explain LONGTEXT NULL,
  row_count INTEGER NOT NULL DEFAULT 0,
  exec_ms INTEGER NOT NULL DEFAULT 0,
  status VARCHAR(32) NOT NULL,
  error_message TEXT NULL,
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_artifacts (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  session_code VARCHAR(64) NOT NULL,
  artifact_type VARCHAR(64) NOT NULL,
  artifact_path VARCHAR(255) NOT NULL,
  artifact_format VARCHAR(32) NOT NULL,
  metadata_json JSON NULL,
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_reports (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  session_code VARCHAR(64) NOT NULL,
  report_title VARCHAR(255) NOT NULL,
  markdown_path VARCHAR(255) NOT NULL,
  html_path VARCHAR(255) NOT NULL,
  pdf_path VARCHAR(255) NOT NULL,
  summary_text TEXT NULL,
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_logs (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  session_code VARCHAR(64) NOT NULL,
  agent_name VARCHAR(64) NOT NULL,
  event_type VARCHAR(64) NOT NULL,
  input_snapshot LONGTEXT NULL,
  output_snapshot LONGTEXT NULL,
  status VARCHAR(32) NOT NULL,
  created_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS ext_weather_daily (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  city VARCHAR(64) NOT NULL,
  dt DATE NOT NULL,
  temperature_mean DECIMAL(8, 2) NULL,
  precipitation_sum DECIMAL(8, 2) NULL,
  source_name VARCHAR(64) NOT NULL,
  fetched_at DATETIME NOT NULL
);

CREATE TABLE IF NOT EXISTS ext_fx_daily (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  base_currency VARCHAR(16) NOT NULL,
  target_currency VARCHAR(16) NOT NULL,
  dt DATE NOT NULL,
  rate_value DECIMAL(16, 6) NOT NULL,
  source_name VARCHAR(64) NOT NULL,
  fetched_at DATETIME NOT NULL
);
