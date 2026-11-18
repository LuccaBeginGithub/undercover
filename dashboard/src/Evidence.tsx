import { date, label, money, type Claim } from "./claims";

function Facts({ pairs }: { readonly pairs: [string, string][] }) {
  return (
    <dl className="facts">
      {pairs.map(([key, value]) => (
        <div key={key}>
          <dt>{key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
export function Evidence({ claim }: { readonly claim: Claim }) {
  const { policy, customer } = claim;
  return (
    <div className="stack">
      <section className="panel">
        <h2>Claim details</h2>
        <Facts
          pairs={[
            ["Incident", date(claim.incident_date)],
            ["Location", claim.incident_location],
            ["Submitted", date(claim.submitted_on)],
            ["Claim type", label(claim.claim_type)],
          ]}
        />
        <h3>Customer statement</h3>
        <p className="story">{claim.story}</p>
        <h3>Items claimed</h3>
        <ul className="items">
          {claim.items.map((item) => (
            <li key={item.description}>
              <span>
                {item.description}
                <small>{label(item.category)}</small>
              </span>
              <span className="numeric">{money(item.amount)}</span>
            </li>
          ))}
        </ul>
      </section>
      <section className="panel">
        <h2>Supporting documents</h2>
        {claim.documents.map((doc) => (
          <details key={doc.name}>
            <summary>{doc.name}</summary>
            <small>{label(doc.type)}</small>
            <p>{doc.content}</p>
          </details>
        ))}
      </section>
      <section className="panel">
        <h2>Policy and coverage</h2>
        <Facts
          pairs={[
            ["Policy", policy.policy_id],
            ["Plan", label(policy.plan)],
            ["Status", label(policy.status)],
            ["Purchased", date(policy.purchased_on)],
            ["Sold through", policy.sold_through],
            ["Destination", policy.trip.destination],
            [
              "Travel dates",
              date(policy.trip.departs_on) +
                " – " +
                date(policy.trip.returns_on),
            ],
            ["Trip cost", money(policy.trip.trip_cost)],
            ["Travelers", policy.travelers.join(", ")],
            ["Add-ons", policy.add_ons.map(label).join(", ") || "None"],
          ]}
        />
        <details>
          <summary>Plan limits and deductible</summary>
          <Facts
            pairs={Object.entries(claim.plan)
              .filter(
                (entry): entry is [string, number] =>
                  typeof entry[1] === "number",
              )
              .map(([key, value]) => [
                label(key),
                key.endsWith("hours") ? String(value) + " hours" : money(value),
              ])}
          />
        </details>
      </section>
      <section className="panel">
        <h2>Customer and claim history</h2>
        <Facts
          pairs={[
            ["Customer", customer.name],
            ["Customer ID", customer.customer_id],
            ["Customer since", date(customer.customer_since)],
            ["Date of birth", date(customer.date_of_birth)],
            ["Email", customer.email],
            ["Phone", customer.phone],
            ["Address", Object.values(customer.address).join(", ")],
          ]}
        />
        {customer.previous_claims.length === 0 ? (
          <p>No earlier claims.</p>
        ) : (
          customer.previous_claims.map((p) => (
            <details key={p.claim_id}>
              <summary>
                {p.claim_id} · {label(p.claim_type)}
              </summary>
              <p>{p.summary}</p>
              <Facts
                pairs={[
                  ["Incident", date(p.incident_date)],
                  ["Filed", date(p.filed_on)],
                  ["Outcome", label(p.outcome)],
                  ["Paid", money(p.amount_paid)],
                ]}
              />
            </details>
          ))
        )}
      </section>
    </div>
  );
}
