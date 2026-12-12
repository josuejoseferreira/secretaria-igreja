-- A conta de suporte não pode ficar bloqueada por tentativas de terceiros.
UPDATE usuarios SET bloqueado=false, falhas_login=0 WHERE login='suporte' AND bloqueado;
ALTER TABLE usuarios ADD CONSTRAINT ck_suporte_sem_bloqueio CHECK (login <> 'suporte' OR NOT bloqueado);
