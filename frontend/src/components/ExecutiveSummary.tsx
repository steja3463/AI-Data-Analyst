import type { ReactNode } from 'react';

function emphasize(text: string, linkEvidence?: (value: string) => ReactNode) {
  return text.split(/(\*\*[^*\n]+\*\*)/).map((part, index) =>
    index % 2 ? <strong key={index}>{linkEvidence?.(part.slice(2, -2)) ?? part.slice(2, -2)}</strong> : part,
  );
}

export default function ExecutiveSummary({ text, formatted, linkEvidence }: {
  text: string; formatted?: string; linkEvidence?: (value: string) => ReactNode;
}) {
  if (!formatted) return <p className="ai-answer-copy">{text}</p>;

  const blocks = formatted.split(/^(#{1,6}[ \t]+(?=\S).+)$/m);
  return (
    <div className="ai-executive-summary">
      {blocks.map((block, index) => {
        if (index % 2) {
          const heading = block.replace(/^#{1,6}[ \t]+/, '').trim();
          return <h4 key={index} className="ai-summary-section-title">{emphasize(heading, linkEvidence)}</h4>;
        }
        return block.trim().split(/\r?\n[ \t]*\r?\n/).filter(Boolean).map((paragraph, position) => (
          <p key={`${index}-${position}`} className="ai-answer-copy">{emphasize(paragraph, linkEvidence)}</p>
        ));
      })}
    </div>
  );
}
