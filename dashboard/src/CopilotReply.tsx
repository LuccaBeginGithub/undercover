import { Children, Fragment, type ReactNode } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

const claimId = /^(CLM-\d+)$/;
const workspaceLink =
  /^#(?:claims\/CLM-\d+|scoreboard(?:\/[A-Za-z0-9-]+)?|queue|settings|improvement)$/;

function withClaims(children: ReactNode) {
  return Children.map(children, (child) =>
    typeof child === "string"
      ? child.split(/\b(CLM-\d+)\b/).map((text, index) =>
          claimId.test(text) ? (
            <a key={index} className="identifier" href={"#claims/" + text}>
              {text}
            </a>
          ) : (
            <Fragment key={index}>{text}</Fragment>
          ),
        )
      : child,
  );
}

const elements: Components = {
  p: ({ children }) => <p>{withClaims(children)}</p>,
  li: ({ children }) => <li>{withClaims(children)}</li>,
  td: ({ children }) => <td>{withClaims(children)}</td>,
  strong: ({ children }) => <strong>{withClaims(children)}</strong>,
  code: ({ children }) => <code>{withClaims(children)}</code>,
  a: ({ href, children }) =>
    href ? <a href={href}>{children}</a> : <span>{withClaims(children)}</span>,
};

export default function CopilotReply({ text }: { readonly text: string }) {
  return (
    <Markdown
      skipHtml
      disallowedElements={["img"]}
      remarkPlugins={[remarkGfm]}
      components={elements}
      urlTransform={(url) => (workspaceLink.test(url) ? url : "")}
    >
      {text}
    </Markdown>
  );
}
