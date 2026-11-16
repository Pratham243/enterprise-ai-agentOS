"""Tests for the Qiskit + SymPy quantum tool."""

import json

import pytest

from backend.app.tools.quantum_tool import QuantumTool


@pytest.mark.asyncio
async def test_bell_state_produces_correlated_measurements():
    """|Φ+⟩ Bell state should yield only |00⟩ and |11⟩ outcomes."""
    tool = QuantumTool()
    raw = await tool.run({"operation": "bell_state"})
    data = json.loads(raw)
    counts = data["measurement_counts"]
    # Only correlated outcomes — never |01⟩ or |10⟩ for a Bell state
    assert set(counts.keys()).issubset({"00", "11"})
    assert data["n_qubits"] == 2
    assert data["circuit_depth"] >= 2


@pytest.mark.asyncio
async def test_build_and_simulate_custom_circuit():
    """Custom gate sequence should run and return probabilities."""
    tool = QuantumTool()
    raw = await tool.run({
        "operation": "build_and_simulate",
        "gates": ["h", "cx"],
        "n_qubits": 2,
        "shots": 500,
    })
    data = json.loads(raw)
    assert data["n_qubits"] == 2
    assert data["shots"] == 500
    assert sum(data["measurement_counts"].values()) == 500
    assert set(data["probabilities"].keys()) <= {"00", "01", "10", "11"}


@pytest.mark.asyncio
async def test_symbolic_verify_hadamard_is_unitary():
    """SymPy should certify that H is unitary (H†H = I)."""
    tool = QuantumTool()
    raw = await tool.run({
        "operation": "symbolic_verify",
        "gates": ["h"],
    })
    data = json.loads(raw)
    assert data["gate_unitaries"]["h"]["is_unitary"] is True


@pytest.mark.asyncio
async def test_symbolic_verify_cnot_is_unitary():
    """CNOT (4×4) should be certified as unitary by SymPy."""
    tool = QuantumTool()
    raw = await tool.run({
        "operation": "symbolic_verify",
        "gates": ["cx"],
    })
    data = json.loads(raw)
    assert data["gate_unitaries"]["cx"]["is_unitary"] is True


@pytest.mark.asyncio
async def test_unknown_operation_returns_error():
    tool = QuantumTool()
    raw = await tool.run({"operation": "does_not_exist"})
    data = json.loads(raw)
    assert "error" in data
