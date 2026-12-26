-- Snowflake trial: made-up tables to try Countersign's exported answers on (docs/setup/snowflake-trial.md).
--
-- Paste all of this into one SQL file in YOUR OWN trial account and run it once, as ACCOUNTADMIN. Everything here is
-- made up. Never run it in a company's account.
--
-- It uses no CREATE OR REPLACE, so it can't overwrite anything. If it stops partway, read the error, run the clean-up in
-- step 9 of the guide, and start again.
--
-- "Row:" is the row of docs/plans/lineage_warehouse.md, section 3.6, that the object should become.

USE ROLE ACCOUNTADMIN;

-- ------------------------------------------------------------------ a small warehouse and a database
-- The smallest size, off after a minute without work, so the free balance lasts.
CREATE WAREHOUSE CONTOSO_TRIAL_WH WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE INITIALLY_SUSPENDED = TRUE;
USE WAREHOUSE CONTOSO_TRIAL_WH;

CREATE DATABASE CONTOSO_TRIAL;
CREATE SCHEMA CONTOSO_TRIAL.RAW;
CREATE SCHEMA CONTOSO_TRIAL.MART;
USE SCHEMA CONTOSO_TRIAL.RAW;

-- ------------------------------------------------------------------ RAW.STORE_ORDERS, loaded from a named stage
-- Row: "a load from a named stage": Traced.
-- The first COPY makes a CSV of 200 made-up orders inside the stage, so no file on your computer is needed. 200 rows,
-- because the load history can take 2 days for a table with fewer than 100 new rows.
CREATE STAGE CONTOSO_TRIAL.RAW.LANDING;

COPY INTO @CONTOSO_TRIAL.RAW.LANDING/orders/orders.csv
FROM (
    SELECT n AS order_id, MOD(n, 10) + 1 AS store_id, DATEADD(day, MOD(n, 90), '2026-01-01'::DATE) AS ordered_on,
           MOD(n * 7, 50) + 1 AS quantity
    FROM (SELECT ROW_NUMBER() OVER (ORDER BY SEQ4()) AS n FROM TABLE(GENERATOR(ROWCOUNT => 200)))
)
FILE_FORMAT = (TYPE = CSV COMPRESSION = NONE) SINGLE = TRUE;

CREATE TABLE CONTOSO_TRIAL.RAW.STORE_ORDERS (order_id INTEGER, store_id INTEGER, ordered_on DATE, quantity INTEGER);

COPY INTO CONTOSO_TRIAL.RAW.STORE_ORDERS
FROM @CONTOSO_TRIAL.RAW.LANDING/orders/
FILE_FORMAT = (TYPE = CSV);

-- ------------------------------------------------------------------ RAW.STAFF_UPLOADS, loaded from your own user stage
-- Row: "a load from a user's own stage": Broken chain, a personal location.
-- @~ is the private stage every user has. Snowflake names it after the user, so this tests that the name is hidden.
COPY INTO @~/contoso_trial/uploads.csv
FROM (
    SELECT n AS upload_id, MOD(n, 10) + 1 AS store_id, MOD(n * 3, 20) + 1 AS hours
    FROM (SELECT ROW_NUMBER() OVER (ORDER BY SEQ4()) AS n FROM TABLE(GENERATOR(ROWCOUNT => 200)))
)
FILE_FORMAT = (TYPE = CSV COMPRESSION = NONE) SINGLE = TRUE;

CREATE TABLE CONTOSO_TRIAL.RAW.STAFF_UPLOADS (upload_id INTEGER, store_id INTEGER, hours INTEGER);

COPY INTO CONTOSO_TRIAL.RAW.STAFF_UPLOADS
FROM @~/contoso_trial/
FILE_FORMAT = (TYPE = CSV);

-- ------------------------------------------------------------------ RAW.PRICE_LIST, typed in by hand
-- Row: "written, but only by queries that read nothing it can name": Broken chain, "it was written 1 time, and nothing
-- says from where". For the first 2 days: couldn't check.
CREATE TABLE CONTOSO_TRIAL.RAW.PRICE_LIST (store_id INTEGER, price NUMBER(10, 2));

INSERT INTO CONTOSO_TRIAL.RAW.PRICE_LIST (store_id, price)
VALUES (1, 9.50), (2, 9.75), (3, 10.00), (4, 10.25), (5, 10.50);

-- ------------------------------------------------------------------ RAW.SPARE_SHELVES, never written
-- Row: "changed inside the window, with no write or load recorded": Broken chain, "nothing wrote or loaded it".
-- For the first 2 days: couldn't check. Leave it empty.
CREATE TABLE CONTOSO_TRIAL.RAW.SPARE_SHELVES (shelf_id INTEGER, store_id INTEGER);

-- ------------------------------------------------------------------ MART.STORE_LIST, made from a query
-- Row: "a write from other tables": follow it to RAW.STORE_ORDERS: Traced.
CREATE TABLE CONTOSO_TRIAL.MART.STORE_LIST AS
SELECT DISTINCT store_id FROM CONTOSO_TRIAL.RAW.STORE_ORDERS;

-- ------------------------------------------------------------------ MART.STORE_TARGETS, written by a procedure that a task calls
-- Row: "a write from other tables": follow it to RAW.STORE_ORDERS: Traced.
-- How a task's work appears in the history isn't documented, so this one settles a "(to confirm)".
CREATE TABLE CONTOSO_TRIAL.MART.STORE_TARGETS (store_id INTEGER, target INTEGER);

CREATE PROCEDURE CONTOSO_TRIAL.MART.FILL_STORE_TARGETS()
RETURNS VARCHAR
LANGUAGE SQL
AS
$$
BEGIN
    INSERT INTO CONTOSO_TRIAL.MART.STORE_TARGETS (store_id, target)
    SELECT store_id, SUM(quantity) * 2 FROM CONTOSO_TRIAL.RAW.STORE_ORDERS GROUP BY store_id;
    RETURN 'done';
END;
$$;

-- It has no schedule and stays suspended, so it runs only this once.
CREATE TASK CONTOSO_TRIAL.MART.FILL_STORE_TARGETS_ONCE
    WAREHOUSE = CONTOSO_TRIAL_WH
AS
    CALL CONTOSO_TRIAL.MART.FILL_STORE_TARGETS();

EXECUTE TASK CONTOSO_TRIAL.MART.FILL_STORE_TARGETS_ONCE;

-- ------------------------------------------------------------------ MART.STORE_SALES, a view
-- Row: "a view": follow it to RAW.STORE_ORDERS: Traced.
CREATE VIEW CONTOSO_TRIAL.MART.STORE_SALES AS
SELECT store_id, ordered_on, SUM(quantity) AS quantity
FROM CONTOSO_TRIAL.RAW.STORE_ORDERS
GROUP BY store_id, ordered_on;

-- ------------------------------------------------------------------ MART.PRICED_SALES, a view on a good and a broken table
-- Row: "a view": follow both: Partly traced, because RAW.PRICE_LIST is broken.
CREATE VIEW CONTOSO_TRIAL.MART.PRICED_SALES AS
SELECT o.order_id, o.store_id, o.quantity * p.price AS amount
FROM CONTOSO_TRIAL.RAW.STORE_ORDERS AS o
JOIN CONTOSO_TRIAL.RAW.PRICE_LIST AS p ON p.store_id = o.store_id;

-- ------------------------------------------------------------------ MART.SALES_BY_STORE, a dynamic table
-- Row: "a view" (a dynamic table is read the same way): follow it to RAW.STORE_ORDERS: Traced.
-- It would refresh once a day, so it is suspended at once: it already has its rows.
CREATE DYNAMIC TABLE CONTOSO_TRIAL.MART.SALES_BY_STORE
    TARGET_LAG = '1 day'
    WAREHOUSE = CONTOSO_TRIAL_WH
AS
SELECT store_id, SUM(quantity) AS quantity
FROM CONTOSO_TRIAL.RAW.STORE_ORDERS
GROUP BY store_id;

ALTER DYNAMIC TABLE CONTOSO_TRIAL.MART.SALES_BY_STORE SUSPEND;

-- ------------------------------------------------------------------ MART.NATIONS, a view on Snowflake's own sample share
-- Row: "in a database from a share": couldn't check, because nobody declared it and the other account can't be seen.
-- It is last on purpose. If it fails because SNOWFLAKE_SAMPLE_DATA isn't in your account, everything above is still made:
-- go on without it.
CREATE VIEW CONTOSO_TRIAL.MART.NATIONS AS
SELECT n_nationkey, n_name FROM SNOWFLAKE_SAMPLE_DATA.TPCH_SF1.NATION;

-- ------------------------------------------------------------------ Has the history arrived? Run this one again after the wait
-- It counts rows only. Right after the setup most counts are 0, which is expected. When every "found" is at least its
-- "expected", go on with step 5 of the guide.
SELECT 'rows the task wrote (a minute after the setup)' AS what, COUNT(*) AS found, 10 AS expected
FROM CONTOSO_TRIAL.MART.STORE_TARGETS
UNION ALL
SELECT 'tables and views listed', COUNT(*), 10
FROM SNOWFLAKE.ACCOUNT_USAGE.TABLES
WHERE table_catalog = 'CONTOSO_TRIAL' AND deleted IS NULL
UNION ALL
SELECT 'what views and dynamic tables read', COUNT(*), 5
FROM SNOWFLAKE.ACCOUNT_USAGE.OBJECT_DEPENDENCIES
WHERE referencing_database = 'CONTOSO_TRIAL'
UNION ALL
SELECT 'writes to tables', COUNT(*), 5
FROM SNOWFLAKE.ACCOUNT_USAGE.ACCESS_HISTORY AS h, LATERAL FLATTEN(input => h.objects_modified) AS m
WHERE m.value:objectName::VARCHAR ILIKE 'CONTOSO_TRIAL.%' AND m.value:objectDomain::VARCHAR ILIKE 'TABLE'
UNION ALL
SELECT 'files loaded', COUNT(*), 2
FROM SNOWFLAKE.ACCOUNT_USAGE.COPY_HISTORY
WHERE table_catalog_name = 'CONTOSO_TRIAL';
