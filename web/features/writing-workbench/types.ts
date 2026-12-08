import type {
  SchemaApplyPolishDecisionsPayload,
  SchemaApplyTargetedRevisionPayload,
  SchemaAutoVerifyChecklistPayload,
  SchemaBrainstormCard,
  SchemaBrainstormCardKind,
  SchemaBuildDocxPayload,
  SchemaCharacterBudget,
  SchemaChecklistSourceType,
  SchemaDisciplinePresetId,
  SchemaDocxExportRecord,
  SchemaFootnoteEntry,
  SchemaGateDownstreamState,
  SchemaGateId,
  SchemaGateMissingReason,
  SchemaGateRecord,
  SchemaGateState,
  SchemaGenerateSectionDraftsPayload,
  SchemaInitWritingProjectPayload,
  SchemaLayoutMeasurementRecord,
  SchemaLayoutMeasurementReport,
  SchemaLayoutSpec,
  SchemaLockGate1Payload,
  SchemaLockGate2Payload,
  SchemaLockGate3Payload,
  SchemaMeasureLayoutPayload,
  SchemaPageMargins,
  SchemaPatchWritingProjectConfigPayload,
  SchemaProposeTargetedRevisionPayload,
  SchemaRevisionSnapshot,
  SchemaRollbackRevisionPayload,
  SchemaRunVoiceClarityPolishPayload,
  SchemaSampleClassification,
  SchemaSaveBrainstormDecisionsPayload,
  SchemaSectionDraft,
  SchemaTargetedRevisionProposal,
  SchemaUnlockGate1Payload,
  SchemaUnlockGate2Payload,
  SchemaUnlockGate3Payload,
  SchemaUpdateChecklistItemPayload,
  SchemaUpdateSectionDraftPayload,
  SchemaVerificationChecklistItem,
  SchemaVoiceClarityPolishRun,
  SchemaWritingBrainstormPayload,
  SchemaWritingDigest,
  SchemaWritingDigestPayload,
  SchemaWritingPhase,
  SchemaWritingProject,
  SchemaWritingProjectSummary,
  SchemaWritingSample,
  SchemaWritingSourceRef,
} from '@/contracts/generated/api'

export type {
  SchemaApplyPolishDecisionsPayload,
  SchemaApplyPolishDecisionsResponse,
  SchemaApplyTargetedRevisionPayload,
  SchemaApplyTargetedRevisionResponse,
  SchemaAutoVerificationCoverage,
  SchemaAutoVerifyChecklistPayload,
  SchemaAutoVerifyChecklistResponse,
  SchemaBrainstormCard,
  SchemaBrainstormCardKind,
  SchemaBrainstormDecision,
  SchemaBrainstormDecisionSubmission,
  SchemaBrainstormOption,
  SchemaBudgetSectionKind,
  SchemaBudgetStatus,
  SchemaBuildDocxPayload,
  SchemaBuildDocxResponse,
  SchemaCharacterBudget,
  SchemaChecklistSourceType,
  SchemaCitationKind,
  SchemaCreateFromLibraryPayload,
  SchemaCreateFromLibraryResponse,
  SchemaDigestOutlineItem,
  SchemaDigestSourceManifestEntry,
  SchemaDigestSourceType,
  SchemaDisciplinePresetId,
  SchemaDocxExportRecord,
  SchemaDriftWarning,
  SchemaFootnoteConsistencyReport,
  SchemaFootnoteEntry,
  SchemaFormatSpecB,
  SchemaGateDownstreamState,
  SchemaGateId,
  SchemaGateMissingReason,
  SchemaGateRecord,
  SchemaGateState,
  SchemaGenerateSectionDraftsPayload,
  SchemaGenerateSectionDraftsResponse,
  SchemaInitWritingProjectPayload,
  SchemaInitWritingProjectResponse,
  SchemaLayoutMeasurementMode,
  SchemaLayoutMeasurementRecord,
  SchemaLayoutMeasurementReport,
  SchemaLayoutSpec,
  SchemaListLibraryProjectsResponse,
  SchemaLockGate1Payload,
  SchemaLockGate1Response,
  SchemaLockGate2Payload,
  SchemaLockGate2Response,
  SchemaLockGate3Payload,
  SchemaLockGate3Response,
  SchemaManualBudgetAdjustment,
  SchemaMeasureLayoutPayload,
  SchemaMeasureLayoutResponse,
  SchemaMeasureWordPdfResponse,
  SchemaPageMargins,
  SchemaPatchWritingProjectConfigPayload,
  SchemaPatchWritingProjectConfigResponse,
  SchemaPolishDecisionState,
  SchemaPolishDecisionSubmission,
  SchemaPolishedParagraph,
  SchemaPrimaryVerificationDetails,
  SchemaProposeTargetedRevisionPayload,
  SchemaProposeTargetedRevisionResponse,
  SchemaReadWritingProjectResponse,
  SchemaRevisionSnapshot,
  SchemaRollbackRevisionPayload,
  SchemaRollbackRevisionResponse,
  SchemaRunVoiceClarityPolishPayload,
  SchemaRunVoiceClarityPolishResponse,
  SchemaSampleClassification,
  SchemaSaveBrainstormDecisionsPayload,
  SchemaSaveBrainstormDecisionsResponse,
  SchemaScanDraftStyleResponse,
  SchemaSectionCharacterBudget,
  SchemaSectionDraft,
  SchemaShortTailLineEntry,
  SchemaStyleEvidenceExcerpt,
  SchemaStyleProfileA,
  SchemaStyleScanCategory,
  SchemaStyleScanFinding,
  SchemaSupplementaryMaterialInput,
  SchemaTailPageMarginStatus,
  SchemaTargetedRevisionProposal,
  SchemaUnlockGate1Payload,
  SchemaUnlockGate1Response,
  SchemaUnlockGate2Payload,
  SchemaUnlockGate2Response,
  SchemaUnlockGate3Payload,
  SchemaUnlockGate3Response,
  SchemaUpdateChecklistItemPayload,
  SchemaUpdateChecklistItemResponse,
  SchemaUpdateSectionDraftPayload,
  SchemaUpdateSectionDraftResponse,
  SchemaVerificationChecklistItem,
  SchemaVerificationMethod,
  SchemaVerificationState,
  SchemaVoiceClarityPolishRun,
  SchemaWebSourceCandidate,
  SchemaWritingBrainstormPayload,
  SchemaWritingBrainstormResponse,
  SchemaWritingDigest,
  SchemaWritingDigestPayload,
  SchemaWritingDigestResponse,
  SchemaWritingPhase,
  SchemaWritingProject,
  SchemaWritingProjectResponse,
  SchemaWritingProjectSummary,
  SchemaWritingSample,
  SchemaWritingSourceRef,
} from '@/contracts/generated/api'

export type WritingProject = SchemaWritingProject
export type WritingPhase = SchemaWritingPhase
export type WritingProjectSummary = SchemaWritingProjectSummary
export type WritingGateRecord = SchemaGateRecord
export type WritingGateState = SchemaGateState
export type WritingGateDownstreamState = SchemaGateDownstreamState
export type WritingGateId = SchemaGateId
export type WritingGateMissingReason = SchemaGateMissingReason
export type WritingLayoutSpec = SchemaLayoutSpec
export type WritingPageMargins = SchemaPageMargins
export type WritingSourceRef = SchemaWritingSourceRef
export type WritingSample = SchemaWritingSample
export type WritingSampleClassification = SchemaSampleClassification
export type WritingDigest = SchemaWritingDigest
export type WritingBrainstormCard = SchemaBrainstormCard
export type WritingBudget = SchemaCharacterBudget
export type WritingChecklistItem = SchemaVerificationChecklistItem
export type WritingSectionDraft = SchemaSectionDraft
export type WritingFootnote = SchemaFootnoteEntry
export type WritingPolishRun = SchemaVoiceClarityPolishRun
export type WritingDocxExport = SchemaDocxExportRecord
export type WritingLayoutMeasurement = SchemaLayoutMeasurementRecord
export type WritingLayoutMeasurementReport = SchemaLayoutMeasurementReport
export type WritingRevisionProposal = SchemaTargetedRevisionProposal
export type WritingRevisionSnapshot = SchemaRevisionSnapshot

/** JSON input after the controller-owned optimistic-version field is removed. */
export type WritingMutationInput<Payload extends { readonly expected_updated_at: string }> = {
  -readonly [Key in keyof Omit<Payload, 'expected_updated_at'>]: Omit<Payload, 'expected_updated_at'>[Key]
}

export type PatchWritingProjectConfigInput = WritingMutationInput<SchemaPatchWritingProjectConfigPayload>
export type WritingDigestInput = WritingMutationInput<SchemaWritingDigestPayload>
export type WritingBrainstormInput = WritingMutationInput<SchemaWritingBrainstormPayload>
export type SaveBrainstormDecisionsInput = WritingMutationInput<SchemaSaveBrainstormDecisionsPayload>
export type LockGate1Input = WritingMutationInput<SchemaLockGate1Payload>
export type UnlockGate1Input = WritingMutationInput<SchemaUnlockGate1Payload>
export type AutoVerifyChecklistInput = WritingMutationInput<SchemaAutoVerifyChecklistPayload>
export type UpdateChecklistItemInput = WritingMutationInput<SchemaUpdateChecklistItemPayload>
export type GenerateSectionDraftsInput = WritingMutationInput<SchemaGenerateSectionDraftsPayload>
export type UpdateSectionDraftInput = WritingMutationInput<SchemaUpdateSectionDraftPayload>
export type LockGate2Input = WritingMutationInput<SchemaLockGate2Payload>
export type UnlockGate2Input = WritingMutationInput<SchemaUnlockGate2Payload>
export type RunVoicePolishInput = WritingMutationInput<SchemaRunVoiceClarityPolishPayload>
export type ApplyPolishDecisionsInput = WritingMutationInput<SchemaApplyPolishDecisionsPayload>
export type BuildDocxInput = WritingMutationInput<SchemaBuildDocxPayload>
export type MeasureLayoutInput = WritingMutationInput<SchemaMeasureLayoutPayload>
export type ProposeRevisionInput = WritingMutationInput<SchemaProposeTargetedRevisionPayload>
export type ApplyRevisionInput = WritingMutationInput<SchemaApplyTargetedRevisionPayload>
export type RollbackRevisionInput = WritingMutationInput<SchemaRollbackRevisionPayload>
export type LockGate3Input = WritingMutationInput<SchemaLockGate3Payload>
export type UnlockGate3Input = WritingMutationInput<SchemaUnlockGate3Payload>

export type InitializeWritingProjectInput = Omit<
  SchemaInitWritingProjectPayload,
  'library_id' | 'selected_sources' | 'layout'
> &
  Partial<Pick<SchemaInitWritingProjectPayload, 'layout'>>

export interface WritingSampleUploadInput {
  classification: SchemaSampleClassification
  file: File
}

export interface WritingChecklistElementSpec {
  key: string
  label: string
  source_type: SchemaChecklistSourceType
  primary_source_required: boolean
  oral_defense_prompt: string
}

export interface WritingDisciplinePresetDefinition {
  id: SchemaDisciplinePresetId
  display_name_zh: string
  display_name_en: string
  description: string
  default_target_pages: number
  layout: SchemaLayoutSpec
  brainstorm_extra_card_kinds: SchemaBrainstormCardKind[]
  checklist_elements: WritingChecklistElementSpec[]
}

export type WritingDisciplinePreset = WritingDisciplinePresetDefinition

export interface WritingPresetsResponse {
  presets: WritingDisciplinePresetDefinition[]
}

export type WritingArtifactKind = 'docx' | 'pdf'
