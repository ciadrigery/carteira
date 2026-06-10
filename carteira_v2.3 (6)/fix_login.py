import re

with open('templates/login.html', 'r', encoding='utf-8') as f:
    c = f.read()

novo = '<div style="background: rgba(183,33,255,0.08); border-radius: 16px; padding: 16px; border: 1px solid rgba(183,33,255,0.2);"><h4 style="font-size: 0.7rem; font-weight: 700; margin-bottom: 12px; text-transform: uppercase; color: var(--neon-cyan);">Credenciais Neon:</h4><p style="font-size: 0.75rem; margin-bottom: 6px;"><strong style="color: #21ff6e;">Aluno:</strong> a4733 / a4733</p><p style="font-size: 0.75rem; margin-bottom: 6px;"><strong style="color: #ffee21;">Professor:</strong> professor@epc.pt / professor123</p><p style="font-size: 0.75rem; margin-bottom: 6px;"><strong style="color: #21ffff;">Diretor:</strong> diretor@epc.pt / diretor123</p><p style="font-size: 0.75rem; margin-bottom: 6px;"><strong style="color: #1abc9c;">Funcionario:</strong> funcionario@epc.pt / funcionario123</p><p style="font-size: 0.75rem;"><strong style="color: #ff21bc;">Admin:</strong> admin@epc.pt / admin123</p></div>'

c2 = re.sub(r'(?s)<div style="background: rgba\(183,33,255,0\.08\).*?</div>', novo, c, count=1)

with open('templates/login.html', 'w', encoding='utf-8') as f:
    f.write(c2)

print("Feito!")
