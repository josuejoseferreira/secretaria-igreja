"""Executa TODOS os testes automatizados em sequência e mostra um resumo (Etapa 9).
Use um banco de TESTE separado (TEST_DATABASE_URL terminando em _test no .env): cada teste recria o esquema desse banco.
Uso:  python rodar_testes.py        (com o ambiente virtual ativado)"""
import glob, os, subprocess, sys, time
aqui = os.path.dirname(os.path.abspath(__file__))
arquivos = sorted(glob.glob(os.path.join(aqui, "test_*.py")))
resumo = []
for f in arquivos:
    nome = os.path.basename(f); t0 = time.time()
    r = subprocess.run([sys.executable, f], cwd=aqui, capture_output=True, text=True, encoding="utf-8", errors="replace")
    saida = (r.stdout or "") + (r.stderr or "")
    falhas = [l for l in saida.splitlines() if l.startswith("FALHA") or "Traceback" in l]
    resumo.append((nome, r.returncode == 0, time.time() - t0, falhas))
    print(f"{'OK   ' if r.returncode == 0 else 'FALHA'} {nome} ({time.time() - t0:.1f}s)")
    if r.returncode != 0:
        print("\n".join("    " + l for l in saida.splitlines()[-25:]))
ok = sum(1 for _, o, _, _ in resumo if o)
print(f"\n{ok}/{len(resumo)} arquivos de teste aprovados.")
sys.exit(0 if ok == len(resumo) else 1)
