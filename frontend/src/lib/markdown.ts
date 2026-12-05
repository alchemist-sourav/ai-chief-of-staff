import DOMPurify from 'dompurify';

const HTML_ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => HTML_ESCAPES[character]);
}

function safeHref(raw: string): string | null {
  const url = raw.trim();
  if (!url) return null;
  if (/^(https?:\/\/|mailto:)/i.test(url)) return url;
  if (url.startsWith('/') && !url.startsWith('//')) return url;
  if (url.startsWith('#')) return url;
  return null;
}

const TOKEN_START = '\uE000';
const TOKEN_END = '\uE001';
const TOKEN_PATTERN = new RegExp(`${TOKEN_START}(\\d+)${TOKEN_END}`, 'g');

export interface MarkdownRenderOptions {
  /**
   * When structured task results are already rendered as cards, drop Markdown
   * tables whose columns describe tasks. Unrelated tables are left untouched.
   */
  suppressTaskTables?: boolean;
}

const TASK_TABLE_IDENTITY_HEADERS = new Set(['task', 'tasks', 'taskname', 'tasktitle', 'title']);
const TASK_TABLE_COLUMN_HEADERS = new Set([
  'task',
  'tasks',
  'taskname',
  'tasktitle',
  'title',
  'status',
  'priority',
  'due',
  'duedate',
  'deadline',
  'description',
  'created',
  'createdat',
  'taskid',
  'id',
  'completed',
  'done',
  'progress',
]);

function normalizeTableHeader(header: string): string {
  return header.toLowerCase().replace(/[^a-z0-9]/g, '');
}

function isTaskTable(headers: string[]): boolean {
  const normalized = headers.map(normalizeTableHeader);
  const recognized = normalized.filter((header) => TASK_TABLE_COLUMN_HEADERS.has(header));
  const hasIdentity = normalized.some((header) => TASK_TABLE_IDENTITY_HEADERS.has(header));
  return hasIdentity && recognized.length >= 2;
}

function renderInline(source: string): string {
  const tokens: string[] = [];
  const stash = (html: string): string => {
    tokens.push(html);
    return `${TOKEN_START}${tokens.length - 1}${TOKEN_END}`;
  };

  let text = escapeHtml(source);

  text = text.replace(/`([^`\n]+)`/g, (_match, code: string) =>
    stash(`<code>${code}</code>`)
  );

  text = text.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (match, label: string, url: string) => {
    const href = safeHref(url);
    if (!href) return match;
    return stash(
      `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer nofollow">${label}</a>`
    );
  });

  text = text.replace(/&lt;(https?:\/\/[^\s&]+)&gt;/g, (_match, url: string) => {
    const href = safeHref(url);
    if (!href) return _match;
    return stash(
      `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer nofollow">${url}</a>`
    );
  });

  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  text = text.replace(/__([^_]+)__/g, '<strong>$1</strong>');
  text = text.replace(/~~([^~]+)~~/g, '<del>$1</del>');
  text = text.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
  text = text.replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, '$1<em>$2</em>');

  return text.replace(TOKEN_PATTERN, (_match, index: string) => tokens[Number(index)] ?? '');
}

const FENCE_PATTERN = /^\s{0,3}(`{3,}|~{3,})\s*([\w+#.-]*)\s*$/;
const HEADING_PATTERN = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const HORIZONTAL_RULE_PATTERN = /^\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/;
const QUOTE_PATTERN = /^\s{0,3}>\s?(.*)$/;
const UNORDERED_LIST_PATTERN = /^(\s*)[-*+]\s+(.*)$/;
const ORDERED_LIST_PATTERN = /^(\s*)\d{1,9}[.)]\s+(.*)$/;
const TABLE_DIVIDER_PATTERN = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/;

interface ListItemInput {
  indent: number;
  ordered: boolean;
  content: string;
}

interface ListItemNode {
  content: string;
  children: ListNode[];
}

interface ListNode {
  ordered: boolean;
  items: ListItemNode[];
}

function indentWidth(raw: string): number {
  return raw.replace(/\t/g, '  ').length;
}

function splitTableRow(line: string): string[] {
  let row = line.trim();
  if (row.startsWith('|')) row = row.slice(1);
  if (row.endsWith('|')) row = row.slice(0, -1);
  return row.split('|').map((cell) => cell.trim());
}

function tableAlignment(cell: string): 'left' | 'center' | 'right' {
  const starts = cell.startsWith(':');
  const ends = cell.endsWith(':');
  if (starts && ends) return 'center';
  if (ends) return 'right';
  return 'left';
}

function alignmentClass(alignment: 'left' | 'center' | 'right'): string {
  if (alignment === 'center') return ' class="md-align-center"';
  if (alignment === 'right') return ' class="md-align-right"';
  return '';
}

function isTableStart(lines: string[], index: number): boolean {
  return (
    lines[index].includes('|') &&
    index + 1 < lines.length &&
    TABLE_DIVIDER_PATTERN.test(lines[index + 1])
  );
}

function isBlockStart(line: string): boolean {
  return (
    !line.trim() ||
    FENCE_PATTERN.test(line) ||
    HEADING_PATTERN.test(line) ||
    HORIZONTAL_RULE_PATTERN.test(line) ||
    QUOTE_PATTERN.test(line) ||
    UNORDERED_LIST_PATTERN.test(line) ||
    ORDERED_LIST_PATTERN.test(line)
  );
}

function renderList(node: ListNode): string {
  const tag = node.ordered ? 'ol' : 'ul';
  const hasTaskItems = node.items.some((item) => /^\[[ xX]\]\s+/.test(item.content));
  const listClass = hasTaskItems ? ' class="task-list"' : '';

  const items = node.items
    .map((item) => {
      const taskMatch = item.content.match(/^\[([ xX])\]\s+(.*)$/);
      if (taskMatch) {
        const checked = taskMatch[1].trim().length > 0;
        const checkbox = checked
          ? '<span class="task-check task-check-checked" aria-hidden="true">&#10003;</span>'
          : '<span class="task-check" aria-hidden="true"></span>';
        const children = item.children.map(renderList).join('');
        return `<li class="task-list-item">${checkbox}${renderInline(taskMatch[2])}${children}</li>`;
      }

      const children = item.children.map(renderList).join('');
      return `<li>${renderInline(item.content)}${children}</li>`;
    })
    .join('');

  return `<${tag}${listClass}>${items}</${tag}>`;
}

function buildList(items: ListItemInput[]): string {
  const roots: ListNode[] = [];
  const stack: { indent: number; node: ListNode }[] = [];

  for (const item of items) {
    while (stack.length > 0 && item.indent < stack[stack.length - 1].indent) {
      stack.pop();
    }

    let current = stack[stack.length - 1];
    const needsNewList =
      !current ||
      item.indent > current.indent ||
      (item.indent === current.indent && current.node.ordered !== item.ordered);

    if (needsNewList) {
      const node: ListNode = { ordered: item.ordered, items: [] };
      if (!current) {
        roots.push(node);
      } else {
        const parentItems = current.node.items;
        const parentItem = parentItems[parentItems.length - 1];
        if (parentItem) {
          parentItem.children.push(node);
        } else {
          roots.push(node);
        }
      }
      stack.push({ indent: item.indent, node });
      current = stack[stack.length - 1];
    }

    current.node.items.push({ content: item.content, children: [] });
  }

  return roots.map(renderList).join('');
}

function renderTable(
  lines: string[],
  start: number
): { html: string; next: number; headers: string[] } | null {
  const headers = splitTableRow(lines[start]);
  const dividers = splitTableRow(lines[start + 1]);
  if (headers.length === 0 || dividers.length !== headers.length) return null;

  const alignments = dividers.map(tableAlignment);
  const headCells = headers
    .map((header, index) => `<th${alignmentClass(alignments[index])}>${renderInline(header)}</th>`)
    .join('');

  const bodyRows: string[] = [];
  let index = start + 2;
  while (index < lines.length && lines[index].trim() && lines[index].includes('|')) {
    const cells = splitTableRow(lines[index]);
    const row = headers
      .map((_header, column) => {
        const value = cells[column] ?? '';
        return `<td${alignmentClass(alignments[column])}>${renderInline(value)}</td>`;
      })
      .join('');
    bodyRows.push(`<tr>${row}</tr>`);
    index += 1;
  }

  const html = [
    '<div class="chat-table-wrap">',
    '<table>',
    `<thead><tr>${headCells}</tr></thead>`,
    bodyRows.length > 0 ? `<tbody>${bodyRows.join('')}</tbody>` : '',
    '</table>',
    '</div>',
  ].join('');

  return { html, next: index, headers };
}

function renderBlocks(lines: string[], options: MarkdownRenderOptions = {}): string {
  let html = '';
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) {
      index += 1;
      continue;
    }

    const fence = line.match(FENCE_PATTERN);
    if (fence) {
      const marker = fence[1];
      const language = fence[2];
      const closing = new RegExp(`^\\s{0,3}${marker[0] === '`' ? '`' : '~'}{${marker.length},}\\s*$`);
      const codeLines: string[] = [];
      index += 1;
      while (index < lines.length && !closing.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const languageClass = language ? ` class="language-${escapeHtml(language)}"` : '';
      html += `<pre><code${languageClass}>${escapeHtml(codeLines.join('\n'))}</code></pre>`;
      continue;
    }

    const heading = line.match(HEADING_PATTERN);
    if (heading) {
      const level = heading[1].length;
      html += `<h${level}>${renderInline(heading[2])}</h${level}>`;
      index += 1;
      continue;
    }

    if (HORIZONTAL_RULE_PATTERN.test(line)) {
      html += '<hr />';
      index += 1;
      continue;
    }

    if (QUOTE_PATTERN.test(line)) {
      const quoteLines: string[] = [];
      while (index < lines.length) {
        const quote = lines[index].match(QUOTE_PATTERN);
        if (!quote) break;
        quoteLines.push(quote[1]);
        index += 1;
      }
      html += `<blockquote>${renderBlocks(quoteLines, options)}</blockquote>`;
      continue;
    }

    if (isTableStart(lines, index)) {
      const table = renderTable(lines, index);
      if (table) {
        if (!(options.suppressTaskTables && isTaskTable(table.headers))) {
          html += table.html;
        }
        index = table.next;
        continue;
      }
    }

    if (UNORDERED_LIST_PATTERN.test(line) || ORDERED_LIST_PATTERN.test(line)) {
      const items: ListItemInput[] = [];
      while (index < lines.length) {
        const unordered = lines[index].match(UNORDERED_LIST_PATTERN);
        const ordered = lines[index].match(ORDERED_LIST_PATTERN);
        if (unordered) {
          items.push({
            indent: indentWidth(unordered[1]),
            ordered: false,
            content: unordered[2],
          });
          index += 1;
          continue;
        }
        if (ordered) {
          items.push({
            indent: indentWidth(ordered[1]),
            ordered: true,
            content: ordered[2],
          });
          index += 1;
          continue;
        }
        if (!lines[index].trim()) {
          const nextLine = lines[index + 1] ?? '';
          if (UNORDERED_LIST_PATTERN.test(nextLine) || ORDERED_LIST_PATTERN.test(nextLine)) {
            index += 1;
            continue;
          }
        }
        break;
      }
      html += buildList(items);
      continue;
    }

    const paragraphLines: string[] = [];
    while (index < lines.length && !isBlockStart(lines[index])) {
      if (isTableStart(lines, index)) break;
      paragraphLines.push(lines[index]);
      index += 1;
    }
    if (paragraphLines.length > 0) {
      html += `<p>${renderInline(paragraphLines.join('\n')).replace(/\n/g, '<br />')}</p>`;
    } else {
      index += 1;
    }
  }

  return html;
}

export function renderMarkdown(markdown: string, options: MarkdownRenderOptions = {}): string {
  if (!markdown) return '';

  const normalized = markdown.replace(/\r\n?/g, '\n');
  const html = renderBlocks(normalized.split('\n'), options);

  if (typeof window === 'undefined') return html;

  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS: [
      'p',
      'br',
      'hr',
      'strong',
      'em',
      'del',
      'code',
      'pre',
      'h1',
      'h2',
      'h3',
      'h4',
      'h5',
      'h6',
      'ul',
      'ol',
      'li',
      'blockquote',
      'a',
      'table',
      'thead',
      'tbody',
      'tr',
      'th',
      'td',
      'div',
      'span',
    ],
    ALLOWED_ATTR: ['href', 'title', 'target', 'rel', 'class'],
    ALLOW_ARIA_ATTR: true,
    ALLOW_DATA_ATTR: false,
  });
}
