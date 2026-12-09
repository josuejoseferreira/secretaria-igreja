-- LGPD (etapa 7): finalidades e bases legais, direitos dos titulares (art. 18), retenção, incidentes e encarregado.
-- Só ADICIONA tabelas/colunas. Nenhum prazo de retenção é inventado: tudo nasce "a definir" e as bases legais nascem "proposta"
-- (precisam ser validadas pela instituição, com assessoria jurídica/encarregado). Nenhum registro destas tabelas pode ser apagado.

CREATE TABLE IF NOT EXISTS lgpd_config(
  id                  int PRIMARY KEY CHECK (id = 1),
  controlador_nome    text,
  encarregado_nome    text,
  encarregado_contato text,
  pequeno_porte       boolean NOT NULL DEFAULT false,   -- agente de tratamento de pequeno porte (prazos de incidente em dobro, Res. CD/ANPD 2/2022): decisão da instituição
  atualizado_em       timestamptz NOT NULL DEFAULT now(),
  atualizado_por_nome text
);
INSERT INTO lgpd_config(id) VALUES (1) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS lgpd_finalidades(
  id                  serial PRIMARY KEY,
  nome                text    NOT NULL UNIQUE,
  descricao           text    NOT NULL,
  dados_tratados      text    NOT NULL,
  sensivel            boolean NOT NULL DEFAULT false,
  hipoteses_candidatas text,                              -- hipóteses a avaliar (art. 7º / art. 11). NÃO é a decisão.
  base_legal          text,                              -- decisão da instituição (preenchida na validação)
  justificativa       text,                              -- por que esta hipótese se aplica (obrigatória para validar)
  status              text    NOT NULL DEFAULT 'proposta' CHECK (status IN ('proposta', 'validada')),
  validada_por_nome   text,
  validada_em         timestamptz,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS lgpd_retencao(
  id               serial PRIMARY KEY,
  categoria        text NOT NULL UNIQUE,
  finalidade       text NOT NULL,
  fundamento       text,
  prazo_texto      text,                                  -- só preenchido pela instituição (nunca por padrão)
  acao_ao_fim      text NOT NULL DEFAULT 'revisar' CHECK (acao_ao_fim IN ('revisar', 'arquivar', 'anonimizar', 'bloquear', 'eliminar_mediante_decisao')),
  status           text NOT NULL DEFAULT 'a_definir' CHECK (status IN ('a_definir', 'definida')),
  proxima_revisao  date,
  observacoes      text,
  atualizado_em    timestamptz NOT NULL DEFAULT now(),
  atualizado_por_nome text
);

CREATE SEQUENCE IF NOT EXISTS lgpd_solicitacoes_seq;
CREATE TABLE IF NOT EXISTS lgpd_solicitacoes(
  id                    serial PRIMARY KEY,
  protocolo             text NOT NULL UNIQUE,
  tipo                  text NOT NULL,
  titular_nome          text NOT NULL,
  titular_contato       text,
  membro_id             int REFERENCES membros(id),
  descricao             text NOT NULL,
  canal                 text,
  recebida_em           date NOT NULL DEFAULT current_date,
  prazo_referencia      date,                              -- referência: 15 dias (art. 19, II); a instituição confirma com o jurídico
  identidade_verificada boolean NOT NULL DEFAULT false,
  situacao              text NOT NULL DEFAULT 'recebida' CHECK (situacao IN ('recebida', 'em_analise', 'concluida')),
  resultado             text CHECK (resultado IN ('atendida', 'atendida_parcialmente', 'negada')),
  decisao_fundamentacao text,
  medida_aplicada       text,
  responsavel_id        int REFERENCES usuarios(id),
  responsavel_nome      text,
  concluida_em          timestamptz,
  created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS lgpd_solicitacao_andamentos(
  id             bigserial PRIMARY KEY,
  solicitacao_id int NOT NULL REFERENCES lgpd_solicitacoes(id),
  acao           text NOT NULL,
  nota           text,
  por_nome       text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE SEQUENCE IF NOT EXISTS lgpd_incidentes_seq;
CREATE TABLE IF NOT EXISTS lgpd_incidentes(
  id                       serial PRIMARY KEY,
  protocolo                text NOT NULL UNIQUE,
  tipo                     text NOT NULL CHECK (tipo IN ('vazamento', 'acesso_indevido', 'perda_documentos', 'roubo_credenciais', 'alteracao_nao_autorizada', 'exposicao_informacoes', 'outro')),
  descricao                text NOT NULL,
  ocorrido_em              date,
  conhecimento_em          date NOT NULL DEFAULT current_date,   -- data em que a instituição tomou ciência (conta o prazo)
  dados_afetados           text,
  titulares_afetados       int,
  medidas_adotadas         text,
  responsavel_nome         text,
  situacao                 text NOT NULL DEFAULT 'aberto' CHECK (situacao IN ('aberto', 'em_analise', 'encerrado')),
  avaliacao_risco          text,
  risco_relevante          boolean,                               -- decisão documentada: pode gerar risco ou dano relevante?
  comunicar_anpd           boolean,
  anpd_comunicada_em       date,
  comunicar_titulares      boolean,
  titulares_comunicados_em date,
  justificativa_decisao    text,
  prazo_comunicacao        date,                                  -- referência: 3 dias úteis do conhecimento (Res. CD/ANPD 15/2024, art. 6º)
  created_by_nome          text NOT NULL,
  created_at               timestamptz NOT NULL DEFAULT now(),
  updated_at               timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS lgpd_incidente_andamentos(
  id          bigserial PRIMARY KEY,
  incidente_id int NOT NULL REFERENCES lgpd_incidentes(id),
  acao        text NOT NULL,
  nota        text,
  por_nome    text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- Estado de conservação do cadastro (marcadores administrativos; não apagam nada)
ALTER TABLE membros ADD COLUMN IF NOT EXISTS retencao_estado text NOT NULL DEFAULT 'normal';
ALTER TABLE membros ADD COLUMN IF NOT EXISTS retencao_motivo text;
ALTER TABLE membros ADD COLUMN IF NOT EXISTS retencao_atualizado_em timestamptz;
ALTER TABLE membros ADD COLUMN IF NOT EXISTS retencao_por_nome text;
DO $$ BEGIN
  ALTER TABLE membros ADD CONSTRAINT ck_membros_retencao CHECK (retencao_estado IN ('normal', 'arquivado', 'em_revisao', 'bloqueado_administrativo'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Nada destas tabelas é apagado; andamentos são imutáveis
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['lgpd_finalidades', 'lgpd_retencao', 'lgpd_solicitacoes', 'lgpd_incidentes', 'lgpd_config']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS tg_%s_sem_exclusao ON %I', t, t);
    EXECUTE format('CREATE TRIGGER tg_%s_sem_exclusao BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION f_bloqueia_exclusao()', t, t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['lgpd_solicitacao_andamentos', 'lgpd_incidente_andamentos']
  LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS tg_%s_imutavel ON %I', t, t);
    EXECUTE format('CREATE TRIGGER tg_%s_imutavel BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION f_registro_permanente()', t, t);
  END LOOP;
END $$;

-- Finalidades PROPOSTAS (mapa do que o sistema realmente faz). As hipóteses abaixo são candidatas a avaliar, NÃO decisões:
-- a instituição escolhe e justifica a base legal de cada finalidade (consentimento não é automático). Validar com assessoria jurídica/encarregado.
INSERT INTO lgpd_finalidades(nome, descricao, dados_tratados, sensivel, hipoteses_candidatas) VALUES
 ('Cadastro de membros e congregados', 'Manter o rol de membros e congregados da igreja e permitir o contato e o acompanhamento pastoral/administrativo.',
  'Nome, data de nascimento, sexo, estado civil, CPF, telefone, e-mail, endereço, filiação, congregação, status e situação de membresia.', true,
  'Dado que revela filiação a organização religiosa (art. 5º, II): avaliar o art. 11 (consentimento específico e destacado, art. 11, I; ou hipótese do art. 11, II, conforme o caso e o que o jurídico validar). O legítimo interesse (art. 7º, IX) não consta do art. 11.'),
 ('Dados eclesiásticos e histórico do membro', 'Registrar a vida eclesiástica do membro (conversão, batismo, recebimento, cargo, desligamento, observações da Secretaria).',
  'Datas e formas de conversão, batismo, recebimento e saída; cargo eclesiástico; histórico e observações.', true,
  'Convicção religiosa e vida eclesiástica (dado sensível): avaliar art. 11, I e as hipóteses do art. 11, II. Observações livres devem seguir o princípio da necessidade (art. 6º, III).'),
 ('Ocorrências eclesiásticas', 'Registrar batismos, casamentos, apresentações e demais ocorrências da vida da igreja, por congregação.',
  'Nome e dados específicos de cada ocorrência (datas, locais, endereço), incluindo, em alguns tipos, crianças.', true,
  'Dado sensível; quando envolver crianças e adolescentes, aplicar o art. 14 (melhor interesse; consentimento específico de um dos pais ou responsável, quando for a base).'),
 ('Foto do membro', 'Identificar visualmente o membro no cadastro.', 'Imagem do rosto enviada pela Secretaria ou pelo próprio membro.', true,
  'Imagem associada ao cadastro religioso: avaliar consentimento específico e destacado (art. 11, I) e a necessidade real da foto.'),
 ('Agenda e aniversariantes', 'Divulgar internamente os aniversariantes da semana e organizar a agenda da igreja.', 'Nome e dia/mês do aniversário.', true,
  'Avaliar se o uso interno é compatível com a finalidade do cadastro e se exige consentimento próprio; limitar a divulgação ao necessário.'),
 ('Portal do Membro (atualização cadastral)', 'Permitir que o membro mantenha os próprios dados atualizados, com conferência da Secretaria antes de valer no cadastro oficial.',
  'Dados pessoais e de endereço enviados pelo membro; fichas pendentes, aprovadas e recusadas.', true,
  'Atende ao princípio da qualidade dos dados (art. 6º, V) e facilita o direito de correção (art. 18, III); a base legal acompanha a do cadastro.'),
 ('Segurança do sistema: contas, sessões e auditoria', 'Controlar o acesso ao sistema, prevenir acessos indevidos e registrar quem fez o quê.',
  'Login, nome, perfil, data/hora, endereço IP, operação realizada (sem senhas nem tokens).', false,
  'Avaliar art. 7º (por exemplo, legítimo interesse, art. 7º, IX, com teste de balanceamento) e as medidas de segurança do art. 46. Para registros que toquem dado sensível, avaliar também o art. 11, II, g (prevenção à fraude e à segurança do titular).'),
 ('Atendimento aos direitos dos titulares e gestão de incidentes', 'Registrar e responder solicitações do art. 18 e incidentes de segurança.',
  'Identificação do solicitante, descrição do pedido ou do incidente, decisões e medidas adotadas.', false,
  'Avaliar art. 7º, II (obrigação legal) e a conservação mínima exigida para o registro de incidentes pela regulamentação da ANPD.')
ON CONFLICT (nome) DO NOTHING;

INSERT INTO lgpd_retencao(categoria, finalidade, fundamento, prazo_texto, status, observacoes) VALUES
 ('Cadastro de membros ativos', 'Manter o rol atualizado', NULL, NULL, 'a_definir', 'Prazo a definir pela instituição.'),
 ('Cadastro de membros desligados ou falecidos', 'Memória e registro institucional', NULL, NULL, 'a_definir', 'Prazo a definir pela instituição, considerando o que for necessário conservar.'),
 ('Histórico e observações do membro', 'Registro das decisões e acompanhamento da Secretaria', NULL, NULL, 'a_definir', 'Rever observações livres: coletar só o necessário (art. 6º, III).'),
 ('Fotos de membros', 'Identificação visual', NULL, NULL, 'a_definir', 'As versões anteriores são arquivadas pelo sistema.'),
 ('Ocorrências eclesiásticas', 'Registro de batismos, casamentos e outras ocorrências', NULL, NULL, 'a_definir', NULL),
 ('Fichas do Portal (aprovadas, recusadas e substituídas)', 'Prova das decisões sobre atualizações cadastrais', NULL, NULL, 'a_definir', NULL),
 ('Auditoria e registros de segurança', 'Rastreabilidade e prevenção de acessos indevidos', NULL, NULL, 'a_definir', 'Imutáveis no sistema; prazo de conservação a definir.'),
 ('Solicitações de titulares (art. 18)', 'Comprovar o atendimento aos direitos dos titulares', NULL, NULL, 'a_definir', NULL),
 ('Registros de incidentes de segurança', 'Cumprir o regulamento de comunicação de incidentes', 'Regulamento de Comunicação de Incidente de Segurança (Res. CD/ANPD 15/2024), art. 10',
  'Mínimo de 5 anos, contados do registro', 'definida', 'Todo incidente, comunicado ou não, deve ficar registrado.')
ON CONFLICT (categoria) DO NOTHING;
