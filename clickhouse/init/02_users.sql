-- Пользователи создаются через environment-переменные ClickHouse
-- Этот файл — заглушка; пароли задаются через CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT.
-- Для production используйте XML-конфиги или SQL-команды с паролями.
--
-- Пароли ${VAR} подставляются из .env при применении через `make ch-init`
-- (envsubst). docker-entrypoint-initdb.d при чистом старте НЕ подставляет env —
-- после `make up` на свежем volume обязательно выполните `make ch-init`.
-- ALTER USER IF EXISTS обновляет пароль идемпотентно при повторном применении.

-- agent_reader — read-only для agent (исследование)
CREATE USER IF NOT EXISTS agent_reader IDENTIFIED BY '${AGENT_READER_PASS}'
SETTINGS max_execution_time = 60, max_memory_usage = 2000000000;
ALTER USER IF EXISTS agent_reader IDENTIFIED BY '${AGENT_READER_PASS}'
SETTINGS max_execution_time = 60, max_memory_usage = 2000000000;
GRANT SELECT ON security_logs.* TO agent_reader;
GRANT SELECT ON system.* TO agent_reader;
GRANT SELECT ON litellm.* TO agent_reader;

-- agent_writer — запись только в proposals и memory
CREATE USER IF NOT EXISTS agent_writer IDENTIFIED BY '${AGENT_WRITER_PASS}';
ALTER USER IF EXISTS agent_writer IDENTIFIED BY '${AGENT_WRITER_PASS}';
GRANT INSERT ON security_logs.rule_proposals TO agent_writer;
GRANT INSERT ON security_logs.asset_proposals TO agent_writer;
GRANT INSERT ON security_logs.agent_memory TO agent_writer;
GRANT SELECT ON security_logs.rule_proposals TO agent_writer;
GRANT SELECT ON security_logs.asset_proposals TO agent_writer;
GRANT SELECT ON security_logs.agent_memory TO agent_writer;

-- agent_promoter — промоушен правил
CREATE USER IF NOT EXISTS agent_promoter IDENTIFIED BY '${AGENT_PROMOTER_PASS}';
ALTER USER IF EXISTS agent_promoter IDENTIFIED BY '${AGENT_PROMOTER_PASS}';
GRANT INSERT ON security_logs.alert_rules TO agent_promoter;
GRANT INSERT ON security_logs.alert_incidents TO agent_promoter;
GRANT SELECT ON security_logs.rule_proposals TO agent_promoter;
GRANT SELECT ON security_logs.asset_proposals TO agent_promoter;
GRANT INSERT ON security_logs.agent_memory TO agent_promoter;
GRANT CREATE VIEW ON security_logs.* TO agent_promoter;
GRANT SELECT ON security_logs.* TO agent_promoter;

-- agent_asset_promoter — промоушен активов (только INSERT в assets,
-- не расширяет права существующих agent_*; симметрично agent_promoter)
CREATE USER IF NOT EXISTS agent_asset_promoter IDENTIFIED BY '${AGENT_ASSET_PROMOTER_PASS}';
ALTER USER IF EXISTS agent_asset_promoter IDENTIFIED BY '${AGENT_ASSET_PROMOTER_PASS}';
GRANT INSERT ON security_logs.assets TO agent_asset_promoter;
GRANT SELECT ON security_logs.assets TO agent_asset_promoter;
GRANT SELECT ON security_logs.asset_proposals TO agent_asset_promoter;

-- vector — приём auditd
CREATE USER IF NOT EXISTS vector IDENTIFIED BY '${VECTOR_PASS}';
ALTER USER IF EXISTS vector IDENTIFIED BY '${VECTOR_PASS}';
GRANT INSERT ON security_logs.audit_events TO vector;
GRANT INSERT ON security_logs.assets TO vector;

-- Range telemetry sinks (central Vector) write to these tables.
-- INSERT-only, least privilege: the shipper never reads.
-- Reference tables range_allowed_flows / range_expected_sources are
-- intentionally NOT granted to vector or any agent_* account — they are
-- deployment configuration written by an operator/admin.
GRANT INSERT ON security_logs.suricata_eve_events TO vector;
GRANT INSERT ON security_logs.network_flows TO vector;
GRANT INSERT ON security_logs.firewall_events TO vector;
GRANT INSERT ON security_logs.http_access_events TO vector;
GRANT INSERT ON security_logs.waf_events TO vector;
GRANT INSERT ON security_logs.app_auth_events TO vector;
GRANT INSERT ON security_logs.host_container_events TO vector;
GRANT INSERT ON security_logs.source_heartbeats TO vector;

-- grafana — визуализация
CREATE USER IF NOT EXISTS grafana IDENTIFIED BY '${GRAFANA_CH_PASS}';
ALTER USER IF EXISTS grafana IDENTIFIED BY '${GRAFANA_CH_PASS}';
GRANT SELECT ON security_logs.* TO grafana;
GRANT SELECT ON litellm.* TO grafana;
