from uuid import UUID

from .contracts import Graph, WorkflowWrite

EXAMPLE_ID = UUID("42e52da6-e85e-4d83-b37d-b8da27217933")


def example_workflow() -> WorkflowWrite:
    nodes = [
        ("start", "start", "Inicio", 240, 0, {}, "Comienza el flujo de adquisición."),
        ("intake", "task", "Registrar solicitud", 240, 100, {"instruction": "Registrar equipos, cantidad y centro de costo."}, "Recopila los datos de una solicitud sintética de equipos."),
        ("budget", "task", "Verificar presupuesto", 240, 200, {"instruction": "Revisar el saldo disponible en el centro de costo."}, "Representa una comprobación presupuestaria."),
        ("policy", "condition", "¿Requiere aprobación?", 240, 300, {"rule": "El importe supera el umbral de la política interna."}, "Deriva la solicitud según la política de compras."),
        ("approval", "human_approval", "Aprobación humana", 0, 405, {"role": "Finance Approver"}, "Representa la revisión de una persona autorizada."),
        ("order", "task", "Crear orden de compra", 240, 510, {"instruction": "Preparar una orden a partir de la solicitud validada."}, "Representa la emisión futura de una orden."),
        ("end", "end", "Fin", 240, 610, {}, "Cierra el diseño del proceso."),
    ]
    paths = [
        ("start", "intake", "next"), ("intake", "budget", "next"),
        ("budget", "policy", "next"), ("policy", "approval", "yes"),
        ("policy", "order", "no"), ("approval", "order", "next"),
        ("order", "end", "next"),
    ]
    return WorkflowWrite(
        name="IT Equipment Procurement Approval",
        description="Diseño sintético para solicitar equipos, revisar presupuesto y aplicar una política de aprobación.",
        status="ready",
        graph=Graph.model_validate({
            "nodes": [
                {"id": key, "type": kind, "name": title, "position": {"x": x, "y": y},
                 "config": config, "description": description}
                for key, kind, title, x, y, config, description in nodes
            ],
            "edges": [
                {"id": f"edge-{i}", "source": source, "target": target, "source_handle": handle}
                for i, (source, target, handle) in enumerate(paths)
            ],
        }),
    )

