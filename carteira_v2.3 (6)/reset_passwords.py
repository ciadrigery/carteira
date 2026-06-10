"""
Script para redefinir as senhas das contas demo para valores fixos.
Corre: python reset_passwords.py
"""
from main import app, db, User
from werkzeug.security import generate_password_hash

CONTAS = [
    ('admin@epc.pt',        'admin123'),
    ('diretor@epc.pt',      'diretor123'),
    ('professor@epc.pt',    'professor123'),
    ('funcionario@epc.pt',  'funcionario123'),
    ('a4733@aluno.epc.pt',  'aluno123'),
]

with app.app_context():
    db.create_all()
    for email, senha in CONTAS:
        user = User.query.filter_by(email=email).first()
        if not user:
            print(f"  [AVISO] Utilizador não encontrado: {email}")
            continue
        user.password_hash = generate_password_hash(senha)
        user.must_change_password = False
        user.is_active = True
        db.session.commit()
        print(f"  [OK] {email}  →  senha: {senha}")

print("\nPronto! Já podes fazer login com as credenciais acima.")
