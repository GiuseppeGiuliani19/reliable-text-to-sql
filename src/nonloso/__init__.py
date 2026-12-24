"""Un LLM che scrive SQL e sa quando è meglio non rispondere."""

import os

# Transformers, se può, scarica dall'Hub moduli compilati e li esegue. Qui non servono, e chi
# interroga il proprio database non deve eseguire codice arrivato dalla rete. Va impostato prima
# di importarlo.
os.environ.setdefault("USE_HUB_KERNELS", "NO")
