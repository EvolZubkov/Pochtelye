import { useRef, useState } from 'react';
import { Button, Modal, SegmentedControl } from '@universityrt/ui-kit';
import type { TemplateSummary } from '../api/templates';
import { t } from '../i18n';
import { EDITOR_URLS } from './EditorFrame';

type EmailTheme = 'light' | 'dark';

interface TemplatePreviewModalProps {
  template: TemplateSummary;
  onClose: () => void;
  onOpen: (template: TemplateSummary) => void;
}

interface PreviewWindow extends Window {
  EmailPreviewTheme?: { set: (theme: EmailTheme) => void };
}

/**
 * Письмо рисует редактор v2: та же разметка, что уйдёт получателю (режим preview в bridge.js).
 * Рамка, переключатель темы письма и кнопки — наши, из UI Kit.
 */
export function TemplatePreviewModal({ template, onClose, onOpen }: TemplatePreviewModalProps) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [theme, setTheme] = useState<EmailTheme>('light');
  const params = new URLSearchParams({ preview: template.id, type: template.scope });

  const applyTheme = (next: EmailTheme) => {
    const inner = frame.current?.contentWindow as PreviewWindow | null | undefined;
    inner?.EmailPreviewTheme?.set(next);
  };
  const chooseTheme = (next: EmailTheme) => {
    setTheme(next);
    applyTheme(next);
  };

  return (
    <Modal
      open
      size="l"
      title={template.name}
      onClose={onClose}
      footer={
        <>
          <SegmentedControl<EmailTheme>
            size="s"
            aria-label={t.templates.emailTheme}
            value={theme}
            onChange={chooseTheme}
            items={[
              { value: 'light', label: t.templates.emailLight },
              { value: 'dark', label: t.templates.emailDark },
            ]}
          />
          <Button variant="secondary" onClick={onClose}>
            {t.templates.close}
          </Button>
          <Button onClick={() => onOpen(template)}>{t.templates.openAndEdit}</Button>
        </>
      }
    >
      <iframe
        ref={frame}
        onLoad={() => applyTheme(theme)}
        className="template-preview-frame"
        src={`${EDITOR_URLS.editor}?${params}`}
        title={`${t.templates.preview}: ${template.name}`}
      />
    </Modal>
  );
}
