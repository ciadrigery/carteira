"""
migrar_bd.py — Migração da base de dados para a v2.2
Executa este script UMA VEZ antes de arrancar o main.py atualizado.

Uso:
    python migrar_bd.py

O que faz:
    1. Adiciona a coluna 'must_change_password' à tabela 'users' (se não existir)
    2. Renomeia 'admin_id' para 'user_id' na tabela 'logs_admin' (se necessário)
    3. Adiciona a coluna 'user_tipo' à tabela 'logs_admin' (se não existir)
    4. Cria a tabela 'historico_chat' em memoria_ia_v3.db (se não existir)

A migração é segura para correr mais do que uma vez — verifica primeiro se
as colunas já existem antes de as adicionar.
"""

import sqlite3
import os

# ── Caminhos ──────────────────────────────────────────────────────────────────
BD_PRINCIPAL = os.path.join('instance', 'escola_epc.db')
BD_IA        = 'memoria_ia_v3.db'

def colunas_existentes(conn, tabela):
    rows = conn.execute(f"PRAGMA table_info({tabela})").fetchall()
    return {r[1] for r in rows}  # r[1] = nome da coluna

def migrar_principal():
    if not os.path.exists(BD_PRINCIPAL):
        print(f"[AVISO] Base de dados não encontrada em '{BD_PRINCIPAL}'. Será criada pelo Flask no próximo arranque.")
        return

    print(f"[INFO] A migrar '{BD_PRINCIPAL}'...")

    with sqlite3.connect(BD_PRINCIPAL) as conn:
        # ── Tabela users ──────────────────────────────────────────────────────
        colunas = colunas_existentes(conn, 'users')

        if 'must_change_password' not in colunas:
            conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")
            print("  [OK] Coluna 'must_change_password' adicionada à tabela 'users'.")
        else:
            print("  [--] 'must_change_password' já existe, sem alterações.")

        # ── Tabela logs_admin ─────────────────────────────────────────────────
        colunas_log = colunas_existentes(conn, 'logs_admin')

        # Adicionar user_tipo se não existir
        if 'user_tipo' not in colunas_log:
            conn.execute("ALTER TABLE logs_admin ADD COLUMN user_tipo TEXT DEFAULT 'admin'")
            print("  [OK] Coluna 'user_tipo' adicionada à tabela 'logs_admin'.")
        else:
            print("  [--] 'user_tipo' já existe em logs_admin, sem alterações.")

        # Renomear admin_id → user_id (SQLite não suporta RENAME COLUMN antes de 3.25)
        # Estratégia: criar nova tabela com o nome correto e copiar dados
        if 'admin_id' in colunas_log and 'user_id' not in colunas_log:
            print("  [INFO] A renomear 'admin_id' para 'user_id' em 'logs_admin'...")
            conn.executescript("""
                BEGIN;

                CREATE TABLE logs_admin_new (
                    id        INTEGER PRIMARY KEY,
                    user_id   INTEGER REFERENCES users(id),
                    user_tipo TEXT DEFAULT 'admin',
                    acao      TEXT,
                    detalhes  TEXT,
                    ip        TEXT,
                    data      TEXT
                );

                INSERT INTO logs_admin_new (id, user_id, user_tipo, acao, detalhes, ip, data)
                SELECT id, admin_id, COALESCE(user_tipo, 'admin'), acao, detalhes, ip, data
                FROM logs_admin;

                DROP TABLE logs_admin;

                ALTER TABLE logs_admin_new RENAME TO logs_admin;

                COMMIT;
            """)
            print("  [OK] 'admin_id' renomeado para 'user_id' com sucesso.")
        else:
            print("  [--] 'user_id' já existe em logs_admin (ou 'admin_id' não existe), sem alterações.")

        conn.commit()

    print(f"[OK] Migração de '{BD_PRINCIPAL}' concluída.\n")

def migrar_ia():
    print(f"[INFO] A verificar '{BD_IA}'...")

    with sqlite3.connect(BD_IA) as conn:
        tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        if 'historico_chat' not in tabelas:
            conn.execute("""
                CREATE TABLE historico_chat (
                    id        INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id   TEXT NOT NULL,
                    pergunta  TEXT NOT NULL,
                    criado_em TEXT NOT NULL
                )
            """)
            conn.commit()
            print(f"  [OK] Tabela 'historico_chat' criada em '{BD_IA}'.")
        else:
            print(f"  [--] 'historico_chat' já existe em '{BD_IA}', sem alterações.")

    print(f"[OK] Migração de '{BD_IA}' concluída.\n")

if __name__ == '__main__':
    print("=" * 50)
    print("  Migração Carteira Escolar EPC → v2.2")
    print("=" * 50)
    migrar_principal()
    migrar_ia()
    print("=" * 50)
    print("  Tudo pronto! Podes arrancar o main.py.")
    print("=" * 50)
