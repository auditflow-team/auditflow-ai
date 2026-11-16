import type { DocRef } from '@/shared/contracts';
import type { AnswerCitation, SearchAnswerResponse } from './answerApi';

export const exactDocument = (a: DocRef | null | undefined, b: DocRef) =>
  !!a && a.document_id === b.document_id && a.version === b.version && a.sha256 === b.sha256;

/** Exact duplicate sentences only; never semantic rewriting or merging. */
export function documentAnswer(answer: SearchAnswerResponse | null, document: DocRef) {
  if (!answer || answer.route !== 'EVIDENCE_ANSWER' || answer.answer_status !== 'ANSWERED'
    || !Array.isArray(answer.hits) || !Array.isArray(answer.claims) || !Array.isArray(answer.citations)
    || !answer.hits.some((h) => exactDocument(h?.document, document))) return [];
  if (!answer.citations.every((c) => c && typeof c.citation_id === 'string' && c.citation_id.trim())) return [];
  const byId = new Map(answer.citations.map((c) => [c.citation_id, c]));
  if (byId.size !== answer.citations.length) return [];
  const sentences = new Map<string, { text: string; citations: AnswerCitation[] }>();
  for (const claim of answer.claims) {
    if (!claim || typeof claim.statement !== 'string') continue;
    const citation = byId.get(claim.citation_id);
    if (!citation || !exactDocument(citation.document, document) || !claim.statement.trim()
      || !Number.isSafeInteger(citation.page) || citation.page < 1
      || typeof citation.quote !== 'string' || !citation.quote.trim()
      || !(citation.section_path === null || typeof citation.section_path === 'string')) continue;
    const key = claim.statement.trim().replace(/\s+/g, ' ');
    const sentence = sentences.get(key) ?? { text: claim.statement.trim(), citations: [] };
    if (!sentence.citations.some((c) => c.page === citation.page && c.section_path === citation.section_path))
      sentence.citations.push(citation);
    sentences.set(key, sentence);
  }
  return [...sentences.values()];
}
