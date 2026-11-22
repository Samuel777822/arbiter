"""Reading a team's code at its frozen commit, and the plain facts that need no AI.

From the tarball: the files worth reading (no dependencies, builds, binaries or lock files), the stack (frameworks from the
manifests), which AI services the code really calls (for 'claims vs reality'), keys that were committed by mistake (counted,
never shown), and size. These facts go to the models as data, and directly to judges."""
from __future__ import annotations

import io
import json
import re
import tarfile
from pathlib import PurePosixPath

SKIP_DIRS = {"node_modules", ".git", "dist", "build", ".next", ".nuxt", "out", "venv", ".venv", "env", "__pycache__", "vendor",
             "coverage", ".gradle", "target", "Pods", ".idea", ".vscode", "bin", "obj", ".dart_tool", ".expo", "android/app/build"}
SKIP_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock", "Cargo.lock", "go.sum", "composer.lock"}
TEXT_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".html", ".css", ".scss", ".java", ".kt", ".go",
            ".rs", ".rb", ".php", ".cs", ".swift", ".dart", ".c", ".cpp", ".h", ".ino", ".sol", ".sql", ".md", ".json", ".yml", ".yaml",
            ".toml", ".txt", ".sh", ".env.example", ".prisma", ".graphql", ".ipynb", ".xml", ".gradle", ".r"}
MAX_FILE_BYTES, MAX_TOTAL_BYTES = 150_000, 3_000_000

AI_PATTERNS = {   # name -> regex over code: what the code really calls (imports, SDKs, endpoints)
    "OpenAI / GPT": r"\bfrom openai\b|\bimport openai\b|require\(['\"]openai['\"]\)|from ['\"]openai['\"]|api\.openai\.com|gpt-[345o]",
    "Anthropic / Claude": r"\banthropic\b|api\.anthropic\.com|claude-[0-9a-z]",
    "Google Gemini": r"google\.generativeai|@google/generative-ai|@google/genai|generativelanguage\.googleapis|gemini-[0-9]",
    "OpenRouter": r"openrouter\.ai",
    "Groq": r"\bgroq\b|api\.groq\.com",
    "Hugging Face": r"huggingface|transformers import|from transformers\b|@huggingface",
    "LangChain": r"\blangchain\b|@langchain",
    "LlamaIndex": r"llama_index|llamaindex",
    "TensorFlow": r"\btensorflow\b|@tensorflow/tfjs|\.tflite\b",
    "PyTorch": r"\bimport torch\b|\bfrom torch\b",
    "scikit-learn": r"\bsklearn\b",
    "Ollama / local LLM": r"\bollama\b",
    "Replicate": r"replicate\.com|\bimport replicate\b",
    "Mistral": r"mistralai|api\.mistral\.ai",
}
SECRET_PATTERNS = [r"sk-[A-Za-z0-9]{32,}", r"sk-ant-[A-Za-z0-9_-]{20,}", r"AIza[0-9A-Za-z_-]{35}", r"ghp_[A-Za-z0-9]{36}",
                   r"AKIA[0-9A-Z]{16}", r"xox[bpa]-[A-Za-z0-9-]{10,}", r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"]
FRAMEWORKS = {"react": "React", "next": "Next.js", "vue": "Vue", "nuxt": "Nuxt", "@angular/core": "Angular", "svelte": "Svelte",
              "express": "Express", "fastify": "Fastify", "@nestjs/core": "NestJS", "vite": "Vite", "tailwindcss": "Tailwind",
              "firebase": "Firebase", "@supabase/supabase-js": "Supabase", "mongoose": "MongoDB", "prisma": "Prisma", "pg": "PostgreSQL",
              "mysql2": "MySQL", "socket.io": "Socket.IO", "react-native": "React Native", "expo": "Expo", "three": "Three.js",
              "stripe": "Stripe", "razorpay": "Razorpay", "ethers": "Ethers.js", "web3": "Web3.js",
              "flask": "Flask", "django": "Django", "fastapi": "FastAPI", "streamlit": "Streamlit", "gradio": "Gradio",
              "sqlalchemy": "SQLAlchemy", "pandas": "pandas", "numpy": "NumPy", "opencv-python": "OpenCV", "psycopg2": "PostgreSQL",
              "pymongo": "MongoDB", "spring-boot": "Spring Boot", "flutter": "Flutter"}


def _skip(path: PurePosixPath) -> bool:
    parts = set(path.parts[:-1])
    return bool(parts & SKIP_DIRS) or path.name in SKIP_FILES or path.name.startswith(".") and path.suffix not in (".example",)


def read_tarball(data: bytes) -> dict:
    """{'files': {path: text}, 'tree': [[path, bytes]], 'skipped': n}. Paths drop GitHub's top folder. Never extracts to disk."""
    files, tree, total, skipped = {}, [], 0, 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            if not member.isfile():
                continue
            parts = PurePosixPath(member.name).parts[1:]
            if not parts or any(p in ("..", "") for p in parts):
                continue
            path = PurePosixPath(*parts)
            tree.append([str(path), member.size])
            if _skip(path) or member.size > MAX_FILE_BYTES or path.suffix.lower() not in TEXT_EXT and path.name not in (
                    "Dockerfile", "Procfile", "Makefile", "requirements.txt"):
                skipped += 1
                continue
            if total + member.size > MAX_TOTAL_BYTES:
                skipped += 1
                continue
            raw = tar.extractfile(member).read()
            if b"\x00" in raw[:2000]:
                skipped += 1
                continue
            files[str(path)] = raw.decode("utf-8", "replace")
            total += member.size
    return {"files": files, "tree": sorted(tree)[:3000], "skipped": skipped}


def facts(snap: dict) -> dict:
    files = snap["files"]
    code = {p: t for p, t in files.items() if not p.endswith((".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".lock"))}
    stack, notes = set(), []
    for path, text in files.items():
        name = PurePosixPath(path).name
        if name == "package.json":
            try:
                pkg = json.loads(text)
                deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
                stack |= {label for key, label in FRAMEWORKS.items() if key in deps}
                stack.add("Node.js")
            except ValueError:
                notes.append(f"{path} is not valid JSON")
        elif name in ("requirements.txt", "pyproject.toml"):
            low = text.lower()
            stack |= {label for key, label in FRAMEWORKS.items() if re.search(rf"(^|\W){re.escape(key)}(\W|$)", low)}
            stack.add("Python")
        elif name in ("pom.xml", "build.gradle", "build.gradle.kts"):
            stack.add("Java/Kotlin")
            if "spring-boot" in text:
                stack.add("Spring Boot")
        elif name == "pubspec.yaml":
            stack.add("Flutter")
        elif name == "go.mod":
            stack.add("Go")
        elif name == "Dockerfile":
            stack.add("Docker")
        elif path.endswith(".ino") or name == "platformio.ini":
            stack.add("Arduino / embedded")
        elif path.endswith(".sol"):
            stack.add("Solidity")
    exts = {}
    for path in code:
        ext = PurePosixPath(path).suffix.lower() or PurePosixPath(path).name
        exts[ext] = exts.get(ext, 0) + 1
    if not any(p.endswith((".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".kt", ".dart", ".rs")) for p in code) and any(
            p.endswith(".html") for p in code):
        stack.add("Static site (HTML/CSS/JS)")
    blob = "\n".join(code.values())
    ai = sorted(name for name, rx in AI_PATTERNS.items() if re.search(rx, blob, re.I))
    lines = sum(t.count("\n") + 1 for t in code.values())
    tests = [p for p in code if re.search(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$", p)]
    in_tests = set(tests)
    # Keys inside test files are usually fakes written to test secret handling: counted apart, so a team is never wrongly flagged.
    secrets = sum(len(re.findall(rx, t)) for p, t in code.items() if p not in in_tests for rx in SECRET_PATTERNS)
    secrets_in_tests = sum(len(re.findall(rx, t)) for p, t in code.items() if p in in_tests for rx in SECRET_PATTERNS)
    return {"stack": sorted(stack), "ai_services_in_code": ai, "secrets_committed": secrets, "secret_like_in_tests": secrets_in_tests,
            "code_files": len(code),
            "lines_of_code": lines, "test_files": len(tests), "extensions": dict(sorted(exts.items(), key=lambda x: -x[1])[:12]),
            "readme": next((t[:6000] for p, t in files.items() if PurePosixPath(p).name.lower() == "readme.md"), ""),
            "notes": notes}


def pick_files(snap: dict, budget_chars: int) -> list[tuple[str, str]]:
    """The files that explain the project best, within a character budget: manifests and entry points first, then the rest of
    the source by importance, tests last. Files that don't fit are listed by name only."""
    files = snap["files"]

    def rank(path: str) -> tuple:
        p = path.lower()
        name = PurePosixPath(p).name
        if name in ("package.json", "requirements.txt", "pyproject.toml", "pom.xml", "go.mod", "pubspec.yaml", "dockerfile"):
            return (0, len(p))
        if re.search(r"(^|/)(main|app|index|server|api|routes?|views?|models?)\.[a-z]+$", p) or "/api/" in p:
            return (1, len(p))
        if re.search(r"test|spec", p):
            return (4, len(p))
        if p.endswith((".md", ".json", ".yml", ".yaml", ".css", ".scss", ".html")):
            return (3, len(p))
        return (2, len(p))

    out, used = [], 0
    for path in sorted(files, key=rank):
        text = files[path]
        if used + len(text) > budget_chars:
            continue
        out.append((path, text))
        used += len(text)
    return out
