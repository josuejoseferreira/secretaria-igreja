# Contas, controle de acesso, credenciais e auditoria

## Estrutura de contas
| Conta | Quem cria | Alcance |
|---|---|---|
| `suporte` (Suporte técnico) | A instalação (`python app.py migrate`). É a única criada automaticamente. | Administrador, com proteção adicional. Pertence ao responsável técnico. |
| Administrador da igreja | O primeiro é cadastrado pelo suporte; os demais, por qualquer administrador. | Todas as congregações e funções. |
| Usuário comum | Um administrador. | Somente as congregações liberadas. |
| Acesso individual de membro (perfil `membro`) | Um administrador, ao liberar o acesso de um cadastro. | Somente o próprio cadastro, no portal. |

No *Portal do Membro*, o envio de informações exige apenas o CPF liberado pelo administrador; a correção de cadastro exige a senha individual daquele CPF (guardada só como hash). Nenhuma delas é conta de usuário. Os logins `admin` e `zack` não são aceitos: cada pessoa usa uma conta individual.

## Responsabilidades
- **Igreja (em regra, a controladora dos dados):** decidir sobre o tratamento e os pedidos dos titulares, designar administradores,
  conceder e revogar acessos, revisar os acessos periodicamente, acompanhar a auditoria e autorizar o suporte.
- **Responsável técnico (em regra, operador):** agir a pedido ou com autorização da igreja, manter sigilo, não copiar dados pessoais sem
  necessidade, informar o que foi feito e proteger os acessos à hospedagem, ao banco e ao repositório.
- **Usuários:** senha pessoal, sem compartilhamento; comunicar suspeita de acesso indevido.

O enquadramento de controlador e operador deve ser confirmado pela instituição, de preferência com orientação jurídica.

## Proteção da conta de suporte
- Outro administrador não altera nome, senha, perfil nem situação dela (403, auditado como `alteracao_conta_tecnica_negada`).
- O banco recusa excluir, renomear, desativar, rebaixar ou trocar o nome dessa conta, e não aceita outro login igual em qualquer grafia.
- Só o titular troca a senha: pela tela, ou com `python app.py senha` no servidor.
- **Nunca é bloqueada** por senhas erradas, para que terceiros não a tranquem. A defesa é o limite por origem (5 falhas em 15 min),
  senha de 9 caracteres ou mais e a auditoria de cada falha. Ataques vindos de muitos endereços não são impedidos só por isso: use senha longa e aleatória.
- Quem administra o banco, o Render, o Neon ou o GitHub pode contornar proteções da aplicação. Restrinja esses acessos.

O suporte tem perfil Administrador e **consegue ver todos os dados**, inclusive sensíveis. A separação é de titularidade e proteção da conta,
não de dados visíveis. Use somente quando necessário.

## Controle de acesso
- Permissões conferidas no servidor, a cada requisição, direto no banco. Desativar ou alterar uma conta vale na hora.
- Contas não são apagadas: desative no desligamento ou na mudança de função.
- O sistema exige ao menos um administrador ativo; ninguém desativa, rebaixa ou desbloqueia a própria conta.
- Sessão bloqueada após 15 minutos sem uso; duração máxima de 8 horas.

## Login e identificação
- A tela identifica quem usa o sistema pelo **login**. O nome completo continua no cadastro e na administração de usuários.
- Um administrador pode alterar o login de outro usuário ou o próprio (não o de `suporte`). Cada alteração, ou recusa, é auditada como `login_alterado`, com o anterior e o novo.
- A tela Auditoria mostra o login **atual** de quem agiu; os registros gravados não mudam, e o histórico de logins fica nos eventos `login_alterado`.

## Credenciais
- Senhas de 8 a 128 caracteres, com letras e números, diferentes do login. O banco guarda somente o hash (Argon2id).
- 5 senhas erradas seguidas bloqueiam contas da igreja e de membros; 5 falhas do mesmo IP em 15 minutos recusam novas tentativas dele.
- A senha do suporte tem no mínimo 9 caracteres, com letras e números.
- `SUPORTE_PASSWORD` só é usada na criação da conta. Depois da instalação, apague-a do `.env` e não a cadastre no Render.
- Guarde senhas em gerenciador de senhas. Nunca as coloque no código, no GitHub, em documentos ou mensagens.
- Ative a verificação em duas etapas em Render, Neon e GitHub.
- Senha criada ou redefinida por um administrador é **provisória**: a pessoa precisa trocá-la antes de usar o sistema.
- Cada usuário troca a própria senha pelo ícone de chave (`/minha-senha`), informando a atual; as outras sessões caem.

## Recuperação de contas
| Situação | Procedimento |
|---|---|
| Usuário esqueceu a senha | Um administrador confirma a identidade, define senha provisória em Configuração > Usuários e, se bloqueada, desbloqueia. |
| Membro do portal | Administrador gera nova credencial no cadastro do membro. |
| Único administrador da igreja sem acesso | O suporte, a pedido autorizado, faz o procedimento acima. |
| Suporte sem acesso | Só com acesso técnico ao ambiente: `python app.py senha` (fica na auditoria como procedimento no servidor). |

## Concessão e revogação
A igreja autoriza cada acesso, com o menor perfil e somente as congregações necessárias. Na saída ou mudança de função, desative a conta
no mesmo dia. Revise a lista de usuários ao menos a cada seis meses (recomendação).

## Auditoria
Os registros identificam o perfil (suporte, administrador, usuário, membro ou servidor). A tabela `auditoria` não pode ser alterada nem apagada pela aplicação. Registra, com o usuário responsável: logins e falhas, criação e
alteração de usuários, desbloqueios, tentativas negadas, criação da conta de suporte e troca de senha no servidor. Nunca grava senhas.

**Limites:** nem toda consulta de dados é registrada, e ações feitas direto no banco ou nos painéis do Render/Neon não aparecem nela.
Registre-as no atendimento e consulte os registros do provedor.

## Atendimento de suporte
1. Registrar quem pediu, quando e por quê.
2. Fazer backup antes de manutenção que altere dados.
3. Fazer apenas o necessário.
4. Informar o que foi feito e conferir a tela Auditoria.
5. Suspeita de acesso indevido: trocar as senhas e registrar em LGPD > Incidentes.

Se o responsável técnico mudar, o login continua `suporte`: troque a senha com `python app.py senha` e revogue os acessos ao Render, Neon e GitHub.
