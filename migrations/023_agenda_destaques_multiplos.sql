-- Agenda: vários eventos em destaque na mesma semana e na mesma congregação (inclusive no mesmo dia).
-- Só troca a restrição de unicidade: antes (semana, congregação) = 1 destaque; agora (semana, compromisso) = 1 linha por compromisso.
-- Nenhuma linha de agenda_destaques é apagada ou alterada: os destaques já cadastrados continuam como estão.
CREATE UNIQUE INDEX IF NOT EXISTS agenda_destaques_compromisso_unico ON agenda_destaques(semana, compromisso_id);
DROP INDEX IF EXISTS agenda_destaques_unico;
