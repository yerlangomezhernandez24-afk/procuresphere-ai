# Matriz de autorización

La fuente exacta de permisos es app.enterprise.core.PERMISSIONS. Cada petición vuelve a seleccionar membresía e identidad. Las escrituras mantienen el rol comprobado durante su transacción. Los estados finales de recepción y conciliación se gobiernan en el módulo oficial.

| Perfil | Escritura principal | Límites |
| --- | --- | --- |
| Solicitante | Crear o editar solicitudes propias y enviarlas. | Ámbito propio. El documento y el portal de proveedor son rutas distintas. |
| Aprobación | Revisar solicitudes, homologación, adjudicación y aprobación de orden según permiso. | Se aplican controles de independencia y presupuesto. |
| Presupuesto | Ajustar presupuestos con versión. | Ámbito de organización y centro conforme al dominio. |
| Compras | Proveedores, cotización, RFQ, órdenes, emisión y recepción. | Permisos diferenciados para aprobar y decidir financieramente. |
| Recepción | Aplicar recepción oficial y revisar Inbox. | Requiere ambos permisos de recepción. Propuesta externa no concede mutación. |
| Cuentas por pagar | Documento, factura, conciliación y excepción, inicio autorizado de workflow. | Decisión financiera independiente. |
| Revisión financiera | Decisiones humanas simuladas y tareas. | Sin medios de pago ni transferencias. |
| Auditoría | Lecturas, analítica, trazas y aprobación independiente de correcciones en integración. | La corrección es acotada a mensajes sin efecto probado. No configura conectores ni cambia expedientes empresariales. |
| Administrador de organización | Membresías, publicaciones de workflows, políticas, analítica e integración. | Puede proponer correcciones. La revisión corresponde a otra identidad autorizada. |
| Proveedor externo | Portal propio, ofertas y documentos autorizados. | Tenant y proveedor se aplican en backend. |
| Workers y credenciales ERP | Jobs registrados, entrega y recepción firmada. | Contrato, organización, alcance y lease. Sin rol financiero. |

[Modelo](THREAT_MODEL.md) · [Permisos en el código](../../backend/app/enterprise/core.py)
