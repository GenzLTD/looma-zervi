import { AdminCard, Pill } from "../components/AdminUi";

export function PlaceholderPage({
  title,
  description,
  capabilities,
  endpoints,
}: {
  title: string;
  description: string;
  capabilities: string[];
  endpoints: string[];
}) {
  return (
    <div className="admin-stack">
      <div className="admin-page-head">
        <div>
          <p className="admin-eyebrow">ADMIN MODULE / P1 READY</p>
          <h2>{title}</h2>
          <p>{description}</p>
        </div>
        <div className="admin-page-head__actions">
          <Pill tone="warn">P1 待接入</Pill>
        </div>
      </div>

      <div className="admin-two-col">
        <AdminCard title="这一块要解决的问题" eyebrow="CAPABILITIES">
          <div className="admin-capability-grid">
            {capabilities.map((item) => (
              <div key={item} className="admin-capability">
                <span>✓</span>
                <strong>{item}</strong>
              </div>
            ))}
          </div>
        </AdminCard>

        <AdminCard title="待接接口" eyebrow="CONTRACT DRAFT">
          <div className="admin-endpoint-list">
            {endpoints.map((endpoint) => (
              <code key={endpoint}>{endpoint}</code>
            ))}
          </div>
          <p className="admin-note">P0 不做假数据；接口只在契约里登记，P1 与后端一起落地。</p>
        </AdminCard>
      </div>
    </div>
  );
}
