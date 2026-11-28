import { Modal } from '@universityrt/ui-kit';
import type { TemplateSummary } from '../api/templates';
import { t } from '../i18n';
import { EDITOR_URLS } from './EditorFrame';

interface TemplatePreviewModalProps {
  template: TemplateSummary;
  onClose: () => void;
}

/** Письмо рисует редактор v2: та же разметка, что уйдёт получателю (режим preview в bridge.js). */
export function TemplatePreviewModal({ template, onClose }: TemplatePreviewModalProps) {
  const params = new URLSearchParams({ preview: template.id, type: template.scope });
  return (
    <Modal open size="l" title={template.name} onClose={onClose}>
      <iframe
        className="template-preview-frame"
        src={`${EDITOR_URLS.editor}?${params}`}
        title={`${t.templates.preview}: ${template.name}`}
      />
    </Modal>
  );
}
