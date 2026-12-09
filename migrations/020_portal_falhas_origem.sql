-- Limite de tentativas da senha do Portal do Membro passa a ser POR ORIGEM (IP): 5 falhas em 15 minutos.
-- Só ADICIONA uma coluna. Guarda apenas o endereço (nenhum dado pessoal, nenhuma senha digitada).
ALTER TABLE portal_falhas ADD COLUMN IF NOT EXISTS ip text;
CREATE INDEX IF NOT EXISTS ix_portal_falhas_ip ON portal_falhas(ip, created_at);
