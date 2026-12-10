# Organizador de Filmes

Aplicação web simples em Python (FastAPI + SQLite) para cadastrar filmes, atribuir notas de 0 a 100 (inteiro ou até 1 casa decimal), listar em ordem da maior para a menor nota, editar avaliações e excluir registros.

## Requisitos

- Python 3.10 ou superior

## Como executar localmente

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Após iniciar o servidor, acesse no navegador:

http://127.0.0.1:8000

O banco de dados SQLite local é criado automaticamente em `data/movies.db` na primeira execução.

## Testes automatizados

```powershell
pip install -r requirements-dev.txt
python -m pytest -v
```
