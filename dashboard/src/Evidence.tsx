import { useLocale } from "./i18n/locale";
import type { Claim } from "./claims";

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
  const { t, date, label, money } = useLocale();
  const { policy, customer } = claim;
  return (
    <div className="stack">
      <section className="panel">
        <h2>{t("Claim details")}</h2>
        <Facts
          pairs={[
            [t("Incident"), date(claim.incident_date)],
            [t("Location"), claim.incident_location],
            [t("Submitted"), date(claim.submitted_on)],
            [t("Claim type"), label(claim.claim_type)],
          ]}
        />
        <h3>{t("Customer statement")}</h3>
        <p className="story">{claim.story}</p>
        <h3>{t("Items claimed")}</h3>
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
        <h2>{t("Supporting documents")}</h2>
        {claim.documents.map((doc) => (
          <details key={doc.name}>
            <summary>{doc.name}</summary>
            <small>{label(doc.type)}</small>
            <p>{doc.content}</p>
          </details>
        ))}
      </section>
      <section className="panel">
        <h2>{t("Policy and coverage")}</h2>
        <Facts
          pairs={[
            [t("Policy"), policy.policy_id],
            [t("Plan"), label(policy.plan)],
            [t("Status"), label(policy.status)],
            [t("Purchased"), date(policy.purchased_on)],
            [t("Sold through"), policy.sold_through],
            [t("Destination"), policy.trip.destination],
            [
              t("Travel dates"),
              date(policy.trip.departs_on) +
                " – " +
                date(policy.trip.returns_on),
            ],
            [t("Trip cost"), money(policy.trip.trip_cost)],
            [t("Travelers"), policy.travelers.join(", ")],
            [t("Add-ons"), policy.add_ons.map(label).join(", ") || t("None")],
          ]}
        />
        <details>
          <summary>{t("Plan limits and deductible")}</summary>
          <Facts
            pairs={Object.entries(claim.plan)
              .filter(
                (entry): entry is [string, number] =>
                  typeof entry[1] === "number",
              )
              .map(([key, value]) => [
                label(key),
                key.endsWith("hours")
                  ? t("{value} hours", { value })
                  : money(value),
              ])}
          />
        </details>
      </section>
      <section className="panel">
        <h2>{t("Customer and claim history")}</h2>
        <Facts
          pairs={[
            [t("Customer"), customer.name],
            [t("Customer ID"), customer.customer_id],
            [t("Customer since"), date(customer.customer_since)],
            [t("Date of birth"), date(customer.date_of_birth)],
            [t("Email"), customer.email],
            [t("Phone"), customer.phone],
            [t("Address"), Object.values(customer.address).join(", ")],
          ]}
        />
        {customer.previous_claims.length === 0 ? (
          <p>{t("No earlier claims.")}</p>
        ) : (
          customer.previous_claims.map((p) => (
            <details key={p.claim_id}>
              <summary>
                {p.claim_id} · {label(p.claim_type)}
              </summary>
              <p>{p.summary}</p>
              <Facts
                pairs={[
                  [t("Incident"), date(p.incident_date)],
                  [t("Filed"), date(p.filed_on)],
                  [t("Outcome"), label(p.outcome)],
                  [t("Paid"), money(p.amount_paid)],
                ]}
              />
            </details>
          ))
        )}
      </section>
    </div>
  );
}
