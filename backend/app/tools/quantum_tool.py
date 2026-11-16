"""Quantum Tool — Qiskit circuit simulation + SymPy symbolic verification.

This tool is registered with the MCP registry so any agent can invoke it
by name without knowing the implementation details.

Capabilities
------------
1. **build_and_simulate** — Build a parameterised quantum circuit with Qiskit,
   run a statevector simulation, and return the measurement probabilities.
2. **symbolic_verify**    — Use SymPy to construct and simplify the symbolic
   unitary matrix for a given gate sequence, then verify algebraic properties
   (e.g. unitarity: U†U = I).
3. **bell_state**         — Convenience shortcut: prepare and measure a 2-qubit
   Bell state to demonstrate quantum entanglement.

Design notes
~~~~~~~~~~~~
- Qiskit's ``AerSimulator`` (from qiskit-aer) is used when available.
  If Aer is not installed, the tool falls back to Qiskit's built-in
  ``StatevectorSimulator`` via qiskit.quantum_info.Statevector.
- SymPy symbolic matrices are computed independently of the Qiskit
  simulation, acting as a formal verification layer.
- Both operations are intentionally kept pure (no I/O, no side-effects)
  so they can be called inside automated experimentation pipelines and
  their outputs logged for reproducibility via MLflow.
"""

from __future__ import annotations

import json
import math
from typing import Any

# ---------------------------------------------------------------------------
# Qiskit imports — graceful degradation if qiskit-aer is absent
# ---------------------------------------------------------------------------
try:
    from qiskit import QuantumCircuit, transpile
    from qiskit.quantum_info import Statevector, state_fidelity
    QISKIT_AVAILABLE = True
except ImportError:  # pragma: no cover
    QISKIT_AVAILABLE = False

try:
    from qiskit_aer import AerSimulator
    AER_AVAILABLE = True
except ImportError:
    AER_AVAILABLE = False

# ---------------------------------------------------------------------------
# SymPy imports
# ---------------------------------------------------------------------------
try:
    from sympy import (
        Matrix, Symbol, cos, sin, exp, I as Im, pi, simplify,
        eye, conjugate, Abs, sqrt as ssqrt, Rational
    )
    from sympy.physics.quantum.gate import (
        HadamardGate, XGate, ZGate, CNotGate
    )
    SYMPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    SYMPY_AVAILABLE = False


# ---------------------------------------------------------------------------
# Core quantum tool class
# ---------------------------------------------------------------------------

class QuantumTool:
    """MCP-compatible quantum circuit simulation and symbolic verification."""

    name = "quantum_circuit"
    description = (
        "Build and simulate parameterised quantum circuits with Qiskit. "
        "Supports Bell state preparation, arbitrary gate sequences, and "
        "SymPy symbolic unitary verification for reproducible quantum experiments."
    )

    # ------------------------------------------------------------------ #
    #  Public API (async for MCP compatibility)                            #
    # ------------------------------------------------------------------ #

    async def run(self, arguments: dict) -> str:
        """Dispatch to the requested operation."""
        operation = arguments.get("operation", "bell_state")
        if operation == "bell_state":
            return await self._bell_state()
        elif operation == "build_and_simulate":
            gates = arguments.get("gates", ["h", "cx"])
            n_qubits = int(arguments.get("n_qubits", 2))
            shots = int(arguments.get("shots", 1024))
            return await self._build_and_simulate(gates, n_qubits, shots)
        elif operation == "symbolic_verify":
            gates = arguments.get("gates", ["h", "cx"])
            return await self._symbolic_verify(gates)
        else:
            return json.dumps({"error": f"Unknown operation: {operation}"})

    # ------------------------------------------------------------------ #
    #  Bell state                                                           #
    # ------------------------------------------------------------------ #

    async def _bell_state(self) -> str:
        if not QISKIT_AVAILABLE:
            return json.dumps({"error": "qiskit not installed"})

        qc = QuantumCircuit(2, 2)
        qc.h(0)        # Hadamard on qubit 0 → superposition
        qc.cx(0, 1)    # CNOT: entangle qubits 0 and 1
        qc.measure([0, 1], [0, 1])

        result = self._simulate(qc, shots=1024)
        sv = Statevector.from_instruction(QuantumCircuit(2).compose(
            QuantumCircuit(2).h(0).cx(0, 1)  # type: ignore[arg-type]
        )) if False else self._statevector(qc.remove_final_measurements(inplace=False))

        return json.dumps({
            "operation": "bell_state",
            "circuit_depth": qc.depth(),
            "n_qubits": 2,
            "gate_count": dict(qc.count_ops()),
            "measurement_counts": result,
            "statevector_amplitudes": sv,
            "interpretation": (
                "Bell state |Φ+⟩ = (|00⟩ + |11⟩)/√2 — perfect entanglement. "
                "The ~50/50 split between |00⟩ and |11⟩ confirms the qubits "
                "are maximally entangled."
            ),
        }, indent=2)

    # ------------------------------------------------------------------ #
    #  Build & simulate                                                    #
    # ------------------------------------------------------------------ #

    async def _build_and_simulate(
        self, gates: list[str], n_qubits: int, shots: int
    ) -> str:
        if not QISKIT_AVAILABLE:
            return json.dumps({"error": "qiskit not installed"})

        qc = QuantumCircuit(n_qubits, n_qubits)
        applied: list[str] = []

        for gate_spec in gates:
            g = gate_spec.lower().strip()
            if g == "h":
                for q in range(n_qubits):
                    qc.h(q)
                applied.append(f"H on all {n_qubits} qubits")
            elif g == "x":
                qc.x(0)
                applied.append("X (NOT) on qubit 0")
            elif g == "z":
                qc.z(0)
                applied.append("Z on qubit 0")
            elif g in ("cx", "cnot") and n_qubits >= 2:
                qc.cx(0, 1)
                applied.append("CX (CNOT) on qubits 0,1")
            elif g == "s":
                qc.s(0)
                applied.append("S (phase) on qubit 0")
            elif g == "t":
                qc.t(0)
                applied.append("T gate on qubit 0")
            elif g == "rz":
                qc.rz(math.pi / 4, 0)
                applied.append("Rz(π/4) on qubit 0")
            else:
                applied.append(f"(skipped unknown gate: {gate_spec})")

        qc.measure(list(range(n_qubits)), list(range(n_qubits)))
        counts = self._simulate(qc, shots=shots)
        sv = self._statevector(qc.remove_final_measurements(inplace=False))

        # Compute probabilities
        probs = {k: round(v / shots, 4) for k, v in counts.items()}

        return json.dumps({
            "operation": "build_and_simulate",
            "n_qubits": n_qubits,
            "shots": shots,
            "circuit_depth": qc.depth(),
            "gate_count": dict(qc.count_ops()),
            "gates_applied": applied,
            "measurement_counts": counts,
            "probabilities": probs,
            "statevector_amplitudes": sv,
        }, indent=2)

    # ------------------------------------------------------------------ #
    #  Symbolic verification via SymPy                                     #
    # ------------------------------------------------------------------ #

    async def _symbolic_verify(self, gates: list[str]) -> str:
        if not SYMPY_AVAILABLE:
            return json.dumps({"error": "sympy not installed"})

        # 1-qubit gate matrices in SymPy
        gate_matrices: dict[str, Any] = {
            "h":  Matrix([[1, 1], [1, -1]]) / ssqrt(2),
            "x":  Matrix([[0, 1], [1, 0]]),
            "z":  Matrix([[1, 0], [0, -1]]),
            "s":  Matrix([[1, 0], [0, exp(Im * pi / 2)]]),
            "t":  Matrix([[1, 0], [0, exp(Im * pi / 4)]]),
        }

        # Build composite unitary for single-qubit gate sequence
        single_qubit_gates = [g.lower() for g in gates if g.lower() in gate_matrices]
        results: dict[str, Any] = {
            "operation": "symbolic_verify",
            "gates_analysed": single_qubit_gates,
            "gate_unitaries": {},
            "composition_check": {},
        }

        for g in single_qubit_gates:
            M = gate_matrices[g]
            Mdagger = M.conjugate().T
            identity_check = simplify(Mdagger * M)
            is_unitary = identity_check == eye(2)
            results["gate_unitaries"][g] = {
                "matrix": str(M),
                "is_unitary": is_unitary,
                "U†U": str(identity_check),
            }

        # Compose the gates into a single unitary and verify
        if single_qubit_gates:
            U = gate_matrices[single_qubit_gates[0]]
            for g in single_qubit_gates[1:]:
                U = gate_matrices[g] * U   # right-to-left application
            U_simplified = simplify(U)
            Udagger = U_simplified.conjugate().T
            composition_unitary_check = simplify(Udagger * U_simplified)
            results["composition_check"] = {
                "composed_unitary": str(U_simplified),
                "is_unitary": composition_unitary_check == eye(2),
                "U†U": str(composition_unitary_check),
            }

        # Also verify 2-qubit CNOT if present
        if "cx" in [g.lower() for g in gates] or "cnot" in [g.lower() for g in gates]:
            # CNOT = |0><0|⊗I + |1><1|⊗X
            CNOT = Matrix([
                [1, 0, 0, 0],
                [0, 1, 0, 0],
                [0, 0, 0, 1],
                [0, 0, 1, 0],
            ])
            cnot_dagger = CNOT.conjugate().T
            cnot_check = simplify(cnot_dagger * CNOT)
            results["gate_unitaries"]["cx"] = {
                "matrix": str(CNOT),
                "is_unitary": cnot_check == eye(4),
                "U†U (4×4)": str(cnot_check),
            }

        return json.dumps(results, indent=2, default=str)

    # ------------------------------------------------------------------ #
    #  Private helpers                                                     #
    # ------------------------------------------------------------------ #

    def _simulate(self, qc: "QuantumCircuit", shots: int = 1024) -> dict[str, int]:
        """Run a circuit and return raw measurement counts."""
        if AER_AVAILABLE:
            simulator = AerSimulator()
            compiled = transpile(qc, simulator)
            job = simulator.run(compiled, shots=shots)
            counts = job.result().get_counts()
        else:
            # Fallback: use Qiskit's built-in Statevector sampler
            sv = Statevector.from_instruction(
                qc.remove_final_measurements(inplace=False)
            )
            counts_raw = sv.sample_counts(shots)
            counts = {str(k): int(v) for k, v in counts_raw.items()}
        return dict(sorted(counts.items()))

    def _statevector(self, qc: "QuantumCircuit") -> list[list[float]]:
        """Return statevector as list of [real, imag] pairs."""
        try:
            sv = Statevector.from_instruction(qc)
            return [[round(float(a.real), 6), round(float(a.imag), 6)]
                    for a in sv.data]
        except Exception:
            return []


# ---------------------------------------------------------------------------
# MCP registration helper (called from mcp/registry.py)
# ---------------------------------------------------------------------------

def register_quantum_tool(registry) -> None:
    """Register the quantum circuit tool with the MCP registry."""
    from backend.app.mcp.registry import MCPToolDefinition
    tool = QuantumTool()
    registry.register(MCPToolDefinition(
        name=tool.name,
        description=tool.description,
        input_schema={
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "enum": ["bell_state", "build_and_simulate", "symbolic_verify"],
                    "description": (
                        "bell_state: prepare and measure a 2-qubit Bell state. "
                        "build_and_simulate: run a custom gate sequence. "
                        "symbolic_verify: SymPy unitarity check."
                    ),
                },
                "gates": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Gate sequence, e.g. ['h', 'cx', 'x']. Used for build_and_simulate and symbolic_verify.",
                },
                "n_qubits": {
                    "type": "integer",
                    "description": "Number of qubits (default 2). Used for build_and_simulate.",
                },
                "shots": {
                    "type": "integer",
                    "description": "Number of measurement shots (default 1024). Used for build_and_simulate.",
                },
            },
            "required": ["operation"],
        },
        handler=tool.run,
    ))
