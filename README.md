# FinanceXS

Aplicativo local e privado de finanças pessoais, com servidor HTTP da biblioteca padrão do Python, SQLite e interface em HTML, CSS e JavaScript sem bibliotecas de gráficos.

## Requisitos

- Python 3.9 ou superior.
- Nenhuma dependência externa.

## Inicialização

Na pasta do projeto, execute:

```powershell
python app.py
```

Abra <http://127.0.0.1:8000>. A aplicação escuta exclusivamente em `127.0.0.1`. Para escolher outra porta, defina `PORT` antes de iniciar, por exemplo:

```powershell
$env:PORT = "8080"
python app.py
```

O banco SQLite é criado automaticamente fora do repositório, nestes locais:

- Windows: `%LOCALAPPDATA%\FinanceXS\finance.db`
- macOS: `~/Library/Application Support/FinanceXS/finance.db`
- Linux: `$XDG_DATA_HOME/financexs/finance.db`; se `XDG_DATA_HOME` não estiver definido, `~/.local/share/financexs/finance.db`

É possível definir `FINANCE_DB_PATH` para usar um caminho de banco diferente. Esse caminho deve ser protegido e armazenado em local privado.

## Recursos

- Entradas fixas, variáveis ou bônus; despesas fixas ou variáveis com categoria; investimentos como aporte ou rendimento manual.
- Resumo mensal detalhado (renda fixa, despesas fixas/variáveis, variável + bônus, aportes, rendimentos e relação acumulada entre rendimentos e aportes); saldo como entradas + rendimentos − despesas, sem descontar aportes.
- Distribuição por categoria, origem das entradas ou movimento dos investimentos.
- Comparativo dos seis meses até o mês selecionado para entradas, despesas e aportes. Rendimentos ficam fora da série de aportes.
- Inclusão, edição, exclusão, busca, filtros por mês/tipo/classificação e exportação CSV.
- Validação no servidor e neutralização de células CSV iniciadas por caracteres interpretados como fórmulas.
- Interface inspirada no FinanceXS legado: painel lateral, paleta roxa com acentos verde/coral, indicadores detalhados, transações agrupadas e formulário modal.

## Migração de banco legado

Ao iniciar, se houver `finance.db` na pasta do projeto e ele não for o banco de destino, o aplicativo importa as transações reconhecidas para o banco definido pela localização padrão ou por `FINANCE_DB_PATH`. Depois de importar e validar o banco de destino, o arquivo legado é arquivado como `finance.db.legacy` junto ao banco de destino e removido do repositório. A migração reconhece tabelas com colunas de data (`date`/`data`), tipo (`type`/`tipo`) e valor (`amount`/`valor`), e mapeia nomes de tipos em inglês e português. Um esquema antigo já presente no banco do usuário é migrado sem apagar a tabela original: ela permanece arquivada no próprio SQLite como `_transactions_legacy` (com sufixo numérico quando necessário). O arquivo legado preserva a base de origem completa; ele também deve ser mantido em local privado ou removido quando não for mais necessário.

Não coloque dados pessoais ou dados fictícios com aparência real no repositório. O banco, os arquivos auxiliares SQLite, caches Python e ambientes virtuais estão ignorados pelo `.gitignore`.

## Backup e remoção

Encerre o servidor antes de copiar `finance.db` e quaisquer cópias legadas (`finance.db*.legacy`) para um local de backup privado. Para restaurar, copie o banco ativo de volta ao caminho configurado. Evite armazenar backups em pastas sincronizadas ou compartilhadas sem proteção adequada.

Para remover os dados, encerre o servidor e exclua `finance.db`, os eventuais arquivos SQLite auxiliares (`finance.db-wal`, `finance.db-shm` e `finance.db-journal`) e quaisquer arquivos legados `finance.db*.legacy` da pasta de dados indicada acima ou do caminho definido por `FINANCE_DB_PATH`. A exclusão é permanente; remova também quaisquer cópias de backup que não queira manter.

## Testes

Os testes usam apenas bancos temporários limpos e não escrevem dados de teste no repositório:

```powershell
python -m unittest -v
```
