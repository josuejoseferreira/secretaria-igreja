-- SOMENTE LEITURA. Rode no banco secretaria_demo (Neon SQL Editor ou psql).
SELECT current_database();                                              -- deve ser secretaria_demo
SELECT arquivo FROM schema_migrations WHERE arquivo >= '022' ORDER BY 1; -- a 023 deve aparecer depois do migrate
SELECT indexname, indexdef FROM pg_indexes WHERE tablename='agenda_destaques'; -- só agenda_destaques_compromisso_unico (sem agenda_destaques_unico)
SELECT count(*) FROM agenda_destaques;                                   -- compare antes e depois do migrate: deve ser igual
