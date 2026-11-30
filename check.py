import torch

print("torch version:", torch.__version__)
print("mps available:", torch.backends.mps.is_available())

dev = "mps" if torch.backends.mps.is_available() else "cpu"
x = torch.randn(1000, 1000, device=dev)
y = x @ x
print("device:", dev)
print("matmul ok:", y.shape)
