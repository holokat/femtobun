"""Deterministic synthetic scene workloads for the retained-renderer comparison."""


def board(moving: int) -> str:
    # Each instrument has a fixed hub and a small orbital marker. The marker
    # traverses both sides of the hub. The whole board stays in the frame.
    rows = ["scene 3072 1728 8"]
    for i in range(216):
        x = 91 + (i % 18) * 170
        y = 72 + (i // 18) * 144
        rows.append(f"{i+1} sphere {x} {y} 57 36 0.07 0.28 0.34 0.29")
        marker = x if i < moving else x+53
        rows.append(f"{i+217} sphere {marker} {y} 57 6 0.95 0.44 0.06 0.13")
        if i < moving:
            rows.append(f"orbit {i+217} 24 {i%24} 53 0 0 0 12 49")
    return "\n".join(rows) + "\n"
