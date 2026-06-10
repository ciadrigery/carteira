"""
IA PROFISSIONAL COM RACIOCÍNIO - Carteira Escolar EPC
Contexto, memória persistente, análise de padrões e respostas inteligentes
FIX: histórico de conversa guardado em SQLite (memoria_ia_v3.db) em vez de RAM
"""

import json
import os
import sqlite3
import requests
from datetime import datetime, timedelta


class IAAvancada:
    def __init__(self, usar_api=True, arquivo_memoria='memoria_ia.json'):
        self.usar_api = usar_api
        self.api_key = os.environ.get('OPENROUTER_API_KEY', '')
        self.arquivo_memoria = arquivo_memoria
        self.memoria = self.carregar_memoria()

        # FIX: base de dados SQLite para o histórico — persiste entre reinícios
        self.db_path = 'memoria_ia_v3.db'
        self._init_historico_db()

        self.conhecimento = {
            'horario': 'A cantina funciona das 12h00 às 14h30, de segunda a sexta-feira.',
            'precos': '🥪 Sandes: 2€-3.50€\n🥤 Sumos: 1.50€\n🍪 Bolachas: 0.80€\n🍎 Fruta: 1€\n🥗 Salada: 3€\n☕ Café: 0.60€',
            'transferencia': 'Usa o botão "Enviar Saldo". Digita o email ou número do destinatário.',
            'xp': 'Ganhas 2 XP por cada euro carregado!',
            'niveis': '🥉 Bronze: 0-100 XP\n🥈 Prata: 100-300 XP\n🥇 Ouro: 300-600 XP\n💎 Platina: 600+ XP',
            'escola': 'Escola Profissional de Chaves (EPC) - Cursos: Informática, Gestão, Turismo, Cozinha, Mecatrónica'
        }

    # ==========================================
    # MEMÓRIA JSON (configurações/preferências)
    # ==========================================

    def carregar_memoria(self):
        if os.path.exists(self.arquivo_memoria):
            try:
                with open(self.arquivo_memoria, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def salvar_memoria(self):
        try:
            with open(self.arquivo_memoria, 'w', encoding='utf-8') as f:
                json.dump(self.memoria, f, indent=4, ensure_ascii=False)
        except Exception:
            pass

    # ==========================================
    # HISTÓRICO DE CONVERSA PERSISTENTE (SQLite)
    # FIX: substituiu dict em RAM por base de dados
    # ==========================================

    def _init_historico_db(self):
        """Cria a tabela de histórico se não existir."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS historico_chat (
                        id        INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id   TEXT NOT NULL,
                        pergunta  TEXT NOT NULL,
                        criado_em TEXT NOT NULL
                    )
                """)
                conn.commit()
        except Exception as e:
            print(f"Erro ao inicializar historico_db: {e}")

    def guardar_pergunta(self, user_id: str, pergunta: str):
        """Guarda a pergunta do utilizador no histórico persistente."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT INTO historico_chat (user_id, pergunta, criado_em) VALUES (?, ?, ?)",
                    (user_id, pergunta, datetime.utcnow().isoformat())
                )
                # Manter só as últimas 10 perguntas por utilizador
                conn.execute("""
                    DELETE FROM historico_chat
                    WHERE user_id = ?
                      AND id NOT IN (
                          SELECT id FROM historico_chat
                          WHERE user_id = ?
                          ORDER BY id DESC
                          LIMIT 10
                      )
                """, (user_id, user_id))
                conn.commit()
        except Exception as e:
            print(f"Erro ao guardar pergunta: {e}")

    def obter_historico(self, user_id: str) -> list:
        """Devolve as últimas 10 perguntas do utilizador."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                rows = conn.execute(
                    "SELECT pergunta FROM historico_chat WHERE user_id = ? ORDER BY id ASC",
                    (user_id,)
                ).fetchall()
                return [r[0] for r in rows]
        except Exception:
            return []

    # ==========================================
    # ANÁLISE DE CONTEXTO
    # ==========================================

    def analisar_contexto(self, pergunta, dados_user, transacoes):
        contexto = {
            'saldo': dados_user.get('saldo', 0) if dados_user else 0,
            'tipo': dados_user.get('tipo', 'aluno') if dados_user else 'aluno',
            'nome': dados_user.get('nome', '') if dados_user else '',
            'ultimas_compras': [],
            'media_gastos': 0,
            'dias_restantes': 0
        }

        if transacoes:
            for t in transacoes[:3]:
                contexto['ultimas_compras'].append(t.get('categoria', 'produto'))

            trinta_dias = datetime.now() - timedelta(days=30)
            compras_recentes = [
                t for t in transacoes
                if datetime.fromisoformat(t['data']) > trinta_dias
            ]
            if compras_recentes:
                total = sum(t['valor'] for t in compras_recentes)
                contexto['media_gastos'] = round(total / 30, 2)
                if contexto['media_gastos'] > 0:
                    contexto['dias_restantes'] = int(contexto['saldo'] / contexto['media_gastos'])

        return contexto

    # ==========================================
    # RESPOSTAS COM RACIOCÍNIO
    # ==========================================

    def responder_com_raciocinio(self, pergunta, contexto, dados_user):
        pergunta_lower = pergunta.lower()

        if 'saldo' in pergunta_lower:
            saldo = contexto['saldo']
            if contexto['dias_restantes'] > 0:
                return (
                    f"💰 O teu saldo atual é **{saldo}€**. Com base nos teus gastos recentes "
                    f"(média de {contexto['media_gastos']}€/dia), deves ter saldo para cerca de "
                    f"**{contexto['dias_restantes']} dias**. Recomendo planeares um carregamento em breve."
                )
            elif contexto['media_gastos'] > 0:
                return (
                    f"💰 O teu saldo atual é **{saldo}€**. Com a tua média de gastos de "
                    f"{contexto['media_gastos']}€/dia, o saldo pode não durar muito. Queres carregar agora?"
                )
            else:
                return f"💰 O teu saldo atual é **{saldo}€**. Ainda não tenho dados suficientes para fazer uma previsão de gastos."

        if 'recomenda' in pergunta_lower or 'sugere' in pergunta_lower:
            if contexto['ultimas_compras']:
                ultimo = contexto['ultimas_compras'][0]
                return (
                    f"🎯 Com base nas tuas compras anteriores, pareces gostar de **{ultimo}**. "
                    "Que tal experimentar uma **sande de frango com queijo** (3.50€) ou um "
                    "**sumo de laranja natural** (1.50€) para acompanhar? 🥪🥤"
                )
            else:
                return "🎯 Recomendo experimentar a **sande de frango** (3.50€) que é a mais vendida, ou um **café com leite** (1.20€) para uma pausa rápida. ☕"

        if any(p in pergunta_lower for p in ['previsão', 'previsao', 'vou gastar']):
            if contexto['dias_restantes'] > 0:
                return (
                    f"📊 Com a tua média de gastos de {contexto['media_gastos']}€/dia, "
                    f"o teu saldo de {contexto['saldo']}€ deve durar aproximadamente "
                    f"**{contexto['dias_restantes']} dias**."
                )
            else:
                return "📊 Ainda não tenho dados suficientes para fazer uma previsão precisa. Usa mais a cantina para eu poder analisar os teus padrões!"

        return None

    # ==========================================
    # RESPOSTAS LOCAIS (sem API)
    # ==========================================

    def responder_local(self, pergunta, dados_user=None):
        pergunta_lower = pergunta.lower()

        if 'horario' in pergunta_lower or 'horário' in pergunta_lower:
            return self.conhecimento['horario']
        if 'preco' in pergunta_lower or 'preço' in pergunta_lower:
            return self.conhecimento['precos']
        if 'transferir' in pergunta_lower:
            return self.conhecimento['transferencia']
        if 'xp' in pergunta_lower:
            return self.conhecimento['xp'] + "\n\n" + self.conhecimento['niveis']
        if 'escola' in pergunta_lower or 'epc' in pergunta_lower:
            return self.conhecimento['escola']
        if 'carregar' in pergunta_lower:
            return "💳 Para carregar saldo, clica no botão **Carregar Saldo** no teu dashboard. Podes escolher 5€, 10€, 20€, 50€ ou 100€."
        if 'senha' in pergunta_lower:
            return "🔐 Se esqueceste a senha, clica em **Recuperar Senha** no ecrã de login."

        return None

    # ==========================================
    # CHAMADA À API OPENROUTER
    # ==========================================

    def chamar_api(self, pergunta, dados_user, contexto, historico: list):
        if not self.usar_api or not self.api_key:
            return None

        try:
            system_prompt = f"""És um assistente inteligente, simpático e profissional da Cantina Escolar da EPC.

## DADOS DO UTILIZADOR
- Nome: {dados_user.get('nome', 'Aluno') if dados_user else 'Aluno'}
- Tipo: {dados_user.get('tipo', 'aluno') if dados_user else 'aluno'}
- Saldo: {contexto['saldo']}€
- Média de gastos: {contexto['media_gastos']}€/dia
- Dias restantes de saldo: {contexto['dias_restantes']}
- Últimas compras: {', '.join(contexto['ultimas_compras']) if contexto['ultimas_compras'] else 'sem histórico'}

## INFORMAÇÕES
- Cantina: 12h00-14h30 (segunda a sexta)
- Transferências gratuitas entre alunos
- Apoio: admin@epc.pt

## REGRAS
- Responde em português de Portugal
- Sê útil, empático e profissional
- Personaliza as respostas com os dados do utilizador
- Se não souberes, admite e oferece ajuda alternativa"""

            # FIX: incluir histórico de conversa nas mensagens enviadas à API
            mensagens = [{"role": "system", "content": system_prompt}]
            for p in historico[:-1]:  # perguntas anteriores como contexto
                mensagens.append({"role": "user", "content": p})
                mensagens.append({"role": "assistant", "content": "..."})
            mensagens.append({"role": "user", "content": pergunta})

            response = requests.post(
                url="https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
                    "messages": mensagens,
                    "max_tokens": 500,
                    "temperature": 0.8
                },
                timeout=30
            )

            if response.status_code == 200:
                data = response.json()
                return data['choices'][0]['message']['content']
            else:
                print(f"API respondeu com status {response.status_code}")
                return None
        except Exception as e:
            print(f"Erro na API OpenRouter: {e}")
            return None

    # ==========================================
    # MÉTODO PRINCIPAL
    # ==========================================

    def responder(self, pergunta, dados_user=None, user_id=None, transacoes=None):
        if not pergunta or len(pergunta.strip()) < 2:
            return "Olá! Podes escrever a tua pergunta? Estou aqui para ajudar! 😊"

        # FIX: guardar e carregar histórico da BD em vez de dict em memória
        if user_id:
            self.guardar_pergunta(str(user_id), pergunta)
            historico = self.obter_historico(str(user_id))
        else:
            historico = [pergunta]

        contexto = self.analisar_contexto(pergunta, dados_user, transacoes or [])

        resposta = self.responder_com_raciocinio(pergunta, contexto, dados_user)
        if resposta:
            return resposta

        resposta = self.responder_local(pergunta, dados_user)
        if resposta:
            return resposta

        if self.usar_api:
            resposta_api = self.chamar_api(pergunta, dados_user or {}, contexto, historico)
            if resposta_api:
                return resposta_api

        nome = dados_user.get('nome', '') if dados_user else ''
        saldo = contexto['saldo']
        return f"Olá {nome}! 😊 Como posso ajudar? Pergunta sobre **saldo, horário, preços, transferências ou XP**. Tens {saldo}€ de saldo disponível."

    # ==========================================
    # ANÁLISE DE VENDAS
    # ==========================================

    def analisar_vendas(self, dados_vendas):
        if not dados_vendas:
            return "Sem dados de vendas para análise no momento."

        analise = "📊 **ANÁLISE DE VENDAS - CANTINA EPC**\n\n"

        if dados_vendas.get('produtos'):
            top = sorted(dados_vendas['produtos'].items(), key=lambda x: x[1], reverse=True)[:5]
            analise += "**🥇 Produtos mais vendidos:**\n"
            for i, (produto, qtd) in enumerate(top, 1):
                analise += f"{i}. {produto}: {qtd} unidades\n"
            analise += "\n"

        if dados_vendas.get('faturamento'):
            analise += f"**💰 Faturamento total:** {dados_vendas['faturamento']:.2f}€\n"
            analise += f"**📈 Média diária:** {dados_vendas['faturamento'] / 30:.2f}€\n\n"

        analise += "**💡 Recomendações:**\n"
        analise += "- Aumentar stock dos produtos mais vendidos\n"
        analise += "- Considerar promoções nos horários de menor movimento\n"
        analise += "- Incentivar carregamentos com bónus de XP\n"

        return analise
