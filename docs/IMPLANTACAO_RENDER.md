# Implantação no Render com banco novo (Neon)

Cada igreja cliente repete este procedimento, com serviço, banco, `SECRET_KEY` e senha de suporte próprios.

O banco antigo **não é apagado nem alterado** em nenhum passo. O banco novo começa sem nenhum dado.

1. **No Render**, desligue o *Auto-Deploy* do serviço, para nada ser publicado antes da hora.
2. **Backup do banco antigo:** com o `.env` local apontando para ele, `python app.py backup` e `python app.py verificar-backup <arquivo>`.
3. **No Neon**, crie um banco vazio chamado `secretaria` (Databases > New database). Copie a URL *pooled* e a URL direta, ambas com `sslmode=require`.
4. **No computador**, no `.env`: `DATABASE_URL` (pooled do banco novo), `DATABASE_URL_DIRECT` (direta do banco novo),
   `SUPORTE_LOGIN=suporte` e `SUPORTE_PASSWORD` (9 caracteres ou mais, com letras e números) e `SECRET_KEY`.
5. `python app.py migrate` e depois `python app.py check`. Deve aparecer *Conta de suporte técnico 'suporte' criada* e *Conexão, extensões e migrations OK*.
   Apague `SUPORTE_PASSWORD` do `.env`.
6. Envie o código ao GitHub.
7. **No Render**, em *Environment*:

   | Variável | Valor |
   |---|---|
   | `DATABASE_URL` | URL pooled do banco novo |
   | `SECRET_KEY` | uma chave nova, longa e aleatória |
   | `SUPORTE_LOGIN` | `suporte` |
   | `HOST` | `0.0.0.0` |
   | `COOKIE_SECURE` | `1` |
   | `TRUST_PROXY` | `1` |

   Remova as variáveis que não estão na tabela e que eram de versões anteriores (inclusive `SUPORTE_PASSWORD`, `DATABASE_URL_DIRECT`, `DEV_SEM_LOGIN` e `R2_*`).
8. Em *Settings*: Build `pip install -r requirements.txt`; Start `python app.py check && gunicorn app:app --bind 0.0.0.0:$PORT`; Health Check Path `/health`.
   O `check` impede a subida se o `DATABASE_URL` apontar para um banco sem as migrations desta versão (como o antigo).
9. *Manual Deploy*. Entre com `suporte`, cadastre o primeiro administrador em Configuração > Usuários e peça que ele troque a senha.
10. Confira: a lista de usuários tem só `suporte` e o administrador criado.

## Enviar ao GitHub
Faça o passo 1 (desligar o Auto-Deploy) antes. Na pasta do projeto, com o conteúdo do ZIP copiado por cima:

    git status
    git add -A
    git commit -m "Contas, troca de senha e documentação"
    git push origin main

Confira no `git status` que `.env` e backups não aparecem.

## Testar depois de publicar
1. `https://<seu-serviço>.onrender.com/health` responde.
2. Entrar como `suporte`; criar o administrador; entrar como ele e trocar a senha provisória.
3. Criar um usuário comum com uma congregação e conferir que ele só vê essa congregação.
4. Cadastrar um membro com foto, liberar o Portal, emitir um relatório e conferir a Auditoria.
5. Fazer um backup do banco novo (`docs/BACKUP_E_RESTAURACAO.md`, que também trata da restauração).

## Login do suporte não funciona
`SUPORTE_PASSWORD` cadastrada no Render **não é usada no login**: ele confere a senha gravada no banco quando a conta foi criada.
No computador, com o `.env` apontando para o mesmo banco do Render:

    python app.py diagnosticar-suporte    # só lê

- Conta não existe: `python app.py migrate`.
- Senha não confere: `python app.py senha`.
- Banco recusado pelo `migrate` por já ter contas: siga este documento com um banco vazio.

Confira também o *Start Command* (com `python app.py check &&`) e `TRUST_PROXY=1`; sem ele, o limite de 5 falhas vale para todos os visitantes juntos.

**Voltar atrás:** publique o commit anterior no Render e restaure o `DATABASE_URL` antigo. O banco antigo permanece como estava.
O que tiver sido lançado no banco novo não passa para o antigo.

**Atenção:** nunca rode `test_*.py` com `TEST_DATABASE_URL` apontando para um banco com dados; os testes apagam o banco.
