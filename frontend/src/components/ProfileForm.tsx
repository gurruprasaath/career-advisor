import { useRef, useState } from 'react'
import { useExtractPdf } from '../api/advise'
import Icon from './icons'

const SAMPLE = `Final year B.Tech CSE student. Comfortable with Python — built several
projects with pandas and matplotlib for data analysis coursework. Completed an
online SQL course and used PostgreSQL in a database project. Did a machine
learning course covering regression and classification with scikit-learn.
Familiar with Git and GitHub from team projects. Basic knowledge of HTML and CSS.`

export interface ProfileFormValues {
  resume_text: string
  education: string
  hours_per_week: number
}

export default function ProfileForm({ onSubmit, initialValues }: {
  onSubmit: (values: ProfileFormValues) => void
  initialValues?: ProfileFormValues | null
}) {
  const [text, setText] = useState(initialValues?.resume_text ?? '')
  const [education, setEducation] = useState(initialValues?.education ?? '')
  const [hours, setHours] = useState(initialValues?.hours_per_week ?? 10)
  const [uploadedFileName, setUploadedFileName] = useState('')
  const [uploadedChars, setUploadedChars] = useState(0)
  const [uploadError, setUploadError] = useState('')
  const [dragging, setDragging] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const extractPdf = useExtractPdf()

  const uploadFile = async (file: File) => {
    setUploadError('')
    if (file.type !== 'application/pdf') {
      setUploadError('Please upload a PDF file.')
      return
    }
    try {
      const data = await extractPdf.mutateAsync(file)
      setText(data.text)
      setUploadedFileName(file.name)
      setUploadedChars(data.text.length)
    } catch (err) {
      setUploadError('Failed to extract PDF: ' + (err instanceof Error ? err.message : String(err)))
    }
  }

  const handleFileInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) uploadFile(file)
  }

  const handleDrop = (e: React.DragEvent<HTMLButtonElement>) => {
    e.preventDefault()
    setDragging(false)
    const file = e.dataTransfer.files?.[0]
    if (file) uploadFile(file)
  }

  const removeUpload = () => {
    setUploadedFileName('')
    setUploadedChars(0)
    setUploadError('')
  }

  return (
    <div className="panel wizard-card">
      <div className="field-head">
        <label htmlFor="profile-background">Your background</label>
        <button type="button" className="link-button" onClick={() => setText(SAMPLE)}>
          Use sample profile
        </button>
      </div>
      <textarea
        id="profile-background"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="e.g. Final year CSE student, built projects with Python and..."
      />

      {uploadError && <div className="error-box upload-error">{uploadError}</div>}

      {uploadedFileName ? (
        <div className="upload-confirm">
          <span className="upload-confirm-text">
            <Icon name="check" size={16} />
            Extracted {uploadedChars.toLocaleString()} characters from {uploadedFileName}.
          </span>
          <button type="button" className="secondary-button" onClick={removeUpload}>Remove</button>
        </div>
      ) : (
        <button
          type="button"
          className={`dropzone ${dragging ? 'dragging' : ''}`}
          disabled={extractPdf.isPending}
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={handleDrop}
        >
          <FileIcon />
          <span>
            {extractPdf.isPending
              ? 'Extracting text from your resume...'
              : 'Drop your resume PDF here, or click to browse'}
          </span>
        </button>
      )}
      <input
        type="file"
        accept="application/pdf"
        ref={fileInputRef}
        hidden
        onChange={handleFileInput}
      />

      <div className="two-col wizard-fields">
        <div>
          <label htmlFor="profile-education">Education (optional)</label>
          <input
            id="profile-education"
            type="text"
            value={education}
            onChange={(e) => setEducation(e.target.value)}
            placeholder="B.Tech Computer Science, 2026"
          />
        </div>
        <div>
          <label htmlFor="profile-hours">Study hours available per week</label>
          <input
            id="profile-hours"
            type="number"
            min="1"
            max="60"
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
          />
        </div>
      </div>

      <div className="wizard-actions">
        <button
          type="button"
          className="primary-button"
          disabled={!text.trim()}
          onClick={() => onSubmit({ resume_text: text, education, hours_per_week: hours })}
        >
          Continue
          <Icon name="chevronRight" size={16} />
        </button>
      </div>
    </div>
  )
}

/** Document-with-arrow glyph; local because the shared icon set has no file icon. */
function FileIcon() {
  return (
    <svg width={22} height={22} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden focusable="false">
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8l-5-5Zm0 0v5h5M12 17v-6m-3 3 3-3 3 3" />
    </svg>
  )
}
