-- Fixed SQL Queries for Oracle Database
-- ======================================

-- The error ORA-00933 occurs because Oracle requires a different syntax for multi-row INSERT statements
-- Here are the corrected queries:

-- ✅ CORRECTED: Insert messages one by one (Oracle-compatible syntax)

-- Insert first message
INSERT INTO ticker_messages (message, is_active, display_order)
VALUES ('✨ NSE GPT is ready to assist', 1, 1);

-- Insert second message
INSERT INTO ticker_messages (message, is_active, display_order)
VALUES ('🔒 Your secure on-premise AI assistant for everyday work', 1, 2);

-- Insert third message
INSERT INTO ticker_messages (message, is_active, display_order)
VALUES ('🆕 New feature is coming - MCP Connector', 1, 3);

-- ✅ ALTERNATIVE: Use Oracle's multi-table INSERT syntax (also works)

INSERT ALL
    INTO ticker_messages (message, is_active, display_order) VALUES ('✨ NSE GPT is ready to assist', 1, 1)
    INTO ticker_messages (message, is_active, display_order) VALUES ('🔒 Your secure on-premise AI assistant for everyday work', 1, 2)
    INTO ticker_messages (message, is_active, display_order) VALUES ('🆕 New feature is coming - MCP Connector', 1, 3)
SELECT * FROM dual;

-- ✅ VERIFY: Check if messages were inserted
SELECT id, message, is_active, display_order
FROM ticker_messages
ORDER BY display_order;

-- ✅ COUNT: Verify total messages
SELECT COUNT(*) AS total_messages
FROM ticker_messages;

-- ✅ ACTIVE COUNT: Verify active messages
SELECT COUNT(*) AS active_messages
FROM ticker_messages
WHERE is_active = 1;

-- Notes:
-- 1. Oracle doesn't support the simple multi-row VALUES syntax like PostgreSQL
-- 2. You must either:
--    a) Insert one row at a time (first method above), OR
--    b) Use INSERT ALL ... SELECT * FROM dual (second method above)
-- 3. Both methods work correctly with your table schema
-- 4. The emoji characters (✨, 🔒, 🆕) are supported in VARCHAR2(4000)