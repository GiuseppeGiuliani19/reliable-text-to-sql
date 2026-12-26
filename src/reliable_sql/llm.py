"""LLM open in locale: più tentativi per domanda in poca memoria video, con la probabilità di ognuno.

`generate` di Transformers rilegge la domanda per ogni tentativo o la tiene copiata per tutti. Qui
la domanda si legge e si conserva una volta sola, tutti i tentativi la condividono e chi finisce
esce subito dal gruppo.
"""

import hashlib
from dataclasses import dataclass

import numpy as np
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from transformers.cache_utils import Cache, DynamicLayer

LLM_MODEL = "Qwen/Qwen3-4B-Instruct-2507"
GB = 1024**3
MAX_NEW_TOKENS = 200
TYPICAL_NEW_TOKENS = 60


@dataclass(frozen=True)
class Request:
    messages: list[dict]
    samples: int = 0  # tentativi casuali oltre a quello deterministico


@dataclass(frozen=True)
class Answer:
    text: str
    logprobs: tuple[float, ...]  # una per token, a temperatura 1
    greedy: bool
    finished: bool


def plan(lengths: list[int], rows: list[int], max_tokens: int) -> list[list[int]]:
    """Raggruppa richieste di lunghezza simile finché stanno in memoria.

    `max_tokens` limita i token da ricordare. Quelli letti in un colpo solo sono al massimo metà,
    perché leggere occupa altra memoria oltre a quella del ricordo.
    """

    def fits(group: list[int]) -> bool:
        read = len(group) * max(lengths[i] for i in group)
        written = sum(rows[i] for i in group) * TYPICAL_NEW_TOKENS
        return read <= max_tokens / 2 and read + written <= max_tokens

    groups: list[list[int]] = []
    for i in sorted(range(len(lengths)), key=lengths.__getitem__):
        if groups and fits([*groups[-1], i]):
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


class _Branch(DynamicLayer):
    """Memoria di un livello del modello: domande lette una volta, più il seguito di ogni tentativo.

    `source` dice a quale domanda appartiene ogni tentativo. Domanda e seguito si uniscono solo
    mentre il livello lavora, quindi la copia per tentativo esiste per un livello alla volta.
    """

    def __init__(self, question: DynamicLayer, source: torch.Tensor):
        super().__init__()
        self.question, self.source = question, source

    def update(self, key_states, value_states, *args, **kwargs):
        keys, values = super().update(key_states, value_states)
        return (
            torch.cat([self.question.keys[self.source], keys], dim=-2),
            torch.cat([self.question.values[self.source], values], dim=-2),
        )

    def get_seq_length(self) -> int:
        return self.question.get_seq_length() + super().get_seq_length()

    def batch_select_indices(self, indices: torch.Tensor) -> None:
        self.source = self.source[indices]
        self.keys, self.values = self.keys[indices], self.values[indices]


def _positions(mask: torch.Tensor) -> torch.Tensor:
    """Posizioni che partono dal primo token vero e non dal riempimento a sinistra."""
    return (mask.cumsum(dim=-1) - 1).clamp(min=0)


class LLM:
    def __init__(self, model_name: str = LLM_MODEL, four_bit: bool | None = None):
        if not torch.cuda.is_available():
            raise RuntimeError("Serve una GPU NVIDIA: su Colab scegli un runtime con GPU T4.")
        memory = torch.cuda.get_device_properties(0).total_memory
        self.four_bit = memory < 10 * GB if four_bit is None else four_bit
        self.model_name = model_name
        # Quanti token possono stare insieme in memoria oltre al modello.
        self.max_tokens = 4000 if memory < 5 * GB else 40_000
        options = {}
        if self.four_bit:
            # Oltre la memoria video Windows usa la RAM, e tutto rallenta di decine di volte.
            torch.cuda.set_per_process_memory_fraction(0.9)
            options = {
                "device_map": {"": 0},
                "quantization_config": BitsAndBytesConfig(
                    load_in_4bit=True,
                    bnb_4bit_quant_type="nf4",
                    bnb_4bit_compute_dtype=torch.float16,
                ),
            }
        self.tokenizer = AutoTokenizer.from_pretrained(model_name, padding_side="left")
        model = AutoModelForCausalLM.from_pretrained(model_name, dtype=torch.float16, **options)
        self.model = (model if self.four_bit else model.to("cuda")).eval()
        self.stop = {self.tokenizer.eos_token_id, self.tokenizer.pad_token_id}
        torch.cuda.empty_cache()

    def _encode(self, messages: list[dict]) -> list[int]:
        text = self.tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        return self.tokenizer(text, add_special_tokens=False)["input_ids"]

    @torch.inference_mode()
    def answer(self, requests: list[Request], temperature: float = 0.8) -> list[list[Answer]]:
        """Per ogni richiesta la risposta deterministica e poi quelle casuali."""
        encoded = [self._encode(request.messages) for request in requests]
        rows = [1 + request.samples for request in requests]
        answers: list[list[Answer]] = [[] for _ in requests]
        for group in plan([len(tokens) for tokens in encoded], rows, self.max_tokens):
            self._answer_group(group, encoded, rows, temperature, answers)
        return answers

    def _pad(self, sequences: list[list[int]]) -> tuple[torch.Tensor, torch.Tensor]:
        batch = self.tokenizer.pad({"input_ids": sequences}, return_tensors="pt").to("cuda")
        return batch["input_ids"], batch["attention_mask"]

    def _answer_group(self, group, encoded, rows, temperature, answers) -> None:
        ids, mask = self._pad([encoded[i] for i in group])
        output = self.model(
            ids,
            attention_mask=mask,
            position_ids=_positions(mask),
            use_cache=True,
            logits_to_keep=1,
        )
        cache, first = output.cache, output.logits[:, -1].float()
        # Seme legato alle domande e non all'ordine: rilanciando si ottengono gli stessi tentativi.
        seed = hashlib.sha256(repr([encoded[i] for i in group]).encode()).digest()[:7]
        generator = torch.Generator("cuda").manual_seed(int.from_bytes(seed, "big"))

        owners = [p for p, i in enumerate(group) for _ in range(rows[i])]
        source = torch.tensor(owners, device="cuda")
        greedy = torch.tensor([n == 0 for i in group for n in range(rows[i])], device="cuda")
        branches = Cache(layers=[_Branch(layer, source) for layer in cache.layers])
        decoded = self._decode(
            branches, first[source], mask[source], greedy, temperature, generator
        )
        for p, item in zip(owners, decoded, strict=True):
            answers[group[p]].append(item)

    def _decode(self, cache, logits, mask, greedy, temperature, generator) -> list[Answer]:
        n = len(logits)
        tokens, logprobs = [[] for _ in range(n)], [[] for _ in range(n)]
        finished = [False] * n
        alive = list(range(n))
        is_greedy = greedy.tolist()
        position = mask.sum(dim=1, keepdim=True)
        for _ in range(MAX_NEW_TOKENS):
            scores = logits.log_softmax(dim=-1)
            sampled = torch.multinomial(
                (scores / temperature).softmax(dim=-1), 1, generator=generator
            )
            chosen = torch.where(greedy[:, None], scores.argmax(dim=-1, keepdim=True), sampled)
            values = scores.gather(1, chosen)[:, 0].tolist()
            keep = []
            for row, (token, value) in enumerate(zip(chosen[:, 0].tolist(), values, strict=True)):
                logprobs[alive[row]].append(value)
                if token in self.stop:
                    finished[alive[row]] = True
                else:
                    tokens[alive[row]].append(token)
                    keep.append(row)
            if not keep:
                break
            if len(keep) < len(alive):
                index = torch.tensor(keep, device="cuda")
                cache.batch_select_indices(index)
                chosen, mask, greedy = chosen[index], mask[index], greedy[index]
                position = position[index]
                alive = [alive[row] for row in keep]
            mask = torch.cat([mask, mask.new_ones(len(mask), 1)], dim=1)
            output = self.model(
                chosen,
                attention_mask=mask,
                position_ids=position,
                cache=cache,
                use_cache=True,
                logits_to_keep=1,
            )
            logits, position = output.logits[:, -1].float(), position + 1
        return [
            Answer(
                self.tokenizer.decode(tokens[i], skip_special_tokens=True),
                tuple(logprobs[i]),
                is_greedy[i],
                finished[i],
            )
            for i in range(n)
        ]

    @torch.inference_mode()
    def yes(self, prompts: list[list[dict]]) -> np.ndarray:
        """Quanto il modello preferisce "yes" a "no", come differenza tra i due punteggi."""
        yes, no = (self.tokenizer.encode(w, add_special_tokens=False)[0] for w in ("yes", "no"))
        encoded = [self._encode(messages) for messages in prompts]
        result = np.zeros(len(prompts))
        for group in plan([len(t) for t in encoded], [1] * len(encoded), self.max_tokens):
            ids, mask = self._pad([encoded[i] for i in group])
            output = self.model(
                ids,
                attention_mask=mask,
                position_ids=_positions(mask),
                use_cache=False,
                logits_to_keep=1,
            )
            logits = output.logits
            result[group] = (logits[:, -1, yes] - logits[:, -1, no]).float().cpu().numpy()
        return result
