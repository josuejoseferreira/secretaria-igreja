-- IDENTIFICAÇÃO DA IGREJA (Fase 1): número oficial do membro nas fichas físicas e históricas da igreja.
-- Só ADICIONA uma coluna anulável, uma restrição de formato e um índice único. Nenhum cadastro existente é alterado:
-- todos continuam com o número vazio até a secretaria regularizar, um a um. Não toca no id interno do banco.
--
-- TEXTO, não número: preserva zeros à esquerda ('0121') e aceita padrões alfanuméricos das fichas antigas ('A-12', '12/B').
-- Formato: 1 a 20 caracteres; letras, dígitos, ponto, barra ou hífen; sem espaços; começa com letra ou dígito.
ALTER TABLE membros ADD COLUMN IF NOT EXISTS numero_identificacao text;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_membros_numero_identificacao_formato') THEN
    ALTER TABLE membros ADD CONSTRAINT ck_membros_numero_identificacao_formato
      CHECK (numero_identificacao IS NULL OR numero_identificacao ~ '^[A-Za-z0-9][A-Za-z0-9./-]{0,19}$');
  END IF;
END $$;

-- Numeração ÚNICA para toda a igreja (todas as congregações). Sem diferenciar maiúsculas de minúsculas.
-- O índice vale para TODOS os cadastros, inclusive os excluídos logicamente: um número histórico nunca é reaproveitado
-- e restaurar um cadastro excluído jamais gera duplicidade. É a última barreira contra gravações simultâneas.
CREATE UNIQUE INDEX IF NOT EXISTS ux_membros_numero_identificacao
  ON membros (upper(numero_identificacao)) WHERE numero_identificacao IS NOT NULL;
