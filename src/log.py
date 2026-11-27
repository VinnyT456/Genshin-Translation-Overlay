"""Console logging. Every message is one line tagged with where it came from, e.g. [capture]."""


def log(tag: str, message: str) -> None:
    # flush=True: the terminal shows the line immediately, even when output is piped.
    print(f"[{tag}] {message}", flush=True)
