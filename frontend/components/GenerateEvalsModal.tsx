"use client";

import React, { useState, useEffect, useMemo } from "react";
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Button,
  Box,
  Typography,
  Card,
  CardContent,
  CircularProgress,
  IconButton,
  Alert,
  TextField,
  MenuItem,
  Checkbox,
  Chip,
  Collapse,
} from "@mui/material";
import { alpha } from "@mui/material/styles";
import {
  IconSparkles,
  IconUpload,
  IconTypography,
  IconUsersGroup,
  IconX,
  IconCheck,
} from "@tabler/icons-react";
import { getApiErrorMessage, jobApi, personaApi, providerApi, questionApi } from "@/lib/api";
import { PersonaResponse, InputStyle, ProviderModelOption } from "@/lib/types";
import { getSourceChip } from "@/lib/theme";
import { usePersonaGeneration } from "@/hooks/usePersonaGeneration";
import { usePersonaEdit } from "@/hooks/usePersonaEdit";
import PersonaGenerationPanel from "@/components/questions/PersonaGenerationPanel";
import LanguageSelect from "@/components/shared/LanguageSelect";
import { actionIconProps } from "@/lib/styles";
import { TESTIDS } from "@/tests/ui-integration/fixtures/testids";

const GENERATE_FLOW_STEPS = [
  { number: 1, eyebrow: "Step 1", title: "Select Personas" },
  { number: 2, eyebrow: "Step 2", title: "Configure Questions" },
];

type ModalStep =
  | "choose_mode"
  | "upload_file"
  | "upload_manual"
  | "generate_personas"
  | "configure_questions"
  | "select_personas"
  | "generating";

interface GenerateEvalsModalProps {
  open: boolean;
  onClose: () => void;
  targetId: number;
  onSuccess: () => void;
  onJobLaunched?: (jobId: number) => void;
  onQuestionsUploaded?: () => Promise<void>;
}

export default function GenerateEvalsModal({
  open,
  onClose,
  targetId,
  onSuccess,
  onJobLaunched,
  onQuestionsUploaded,
}: GenerateEvalsModalProps) {
  const [step, setStep] = useState<ModalStep>("choose_mode");
  const [selectedMode, setSelectedMode] = useState<"generate" | "upload" | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Persona generation (shared hook)
  const personaGen = usePersonaGeneration(targetId);

  // Persona edit (shared hook)
  const personaEdit = usePersonaEdit({
    onSaved: (personaId, updated) => personaGen.updatePersona(personaId, updated),
    onError: setError,
  });

  // Rejection tracking
  const [rejectedPersonaIds, setRejectedPersonaIds] = useState<Set<number>>(new Set());

  // Existing personas (for select_personas flow)
  const [existingPersonas, setExistingPersonas] = useState<PersonaResponse[]>([]);
  const [selectedExistingIds, setSelectedExistingIds] = useState<number[]>([]);

  // Generation config
  const [numQuestions, setNumQuestions] = useState(30);
  const [inputStyle, setInputStyle] = useState<InputStyle>(InputStyle.BRIEF);
  const [languages, setLanguages] = useState<string[]>(["English"]);
  const [availableModels, setAvailableModels] = useState<ProviderModelOption[]>([]);
  const [selectedModel, setSelectedModel] = useState("");
  const [personaModel, setPersonaModel] = useState("");
  const [generatingQuestions, setGeneratingQuestions] = useState(false);

  // Upload state
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);

  // Manual type state
  const [manualQuestions, setManualQuestions] = useState("");

  useEffect(() => {
    if (!open) {
      return;
    }
    let isMounted = true;
    providerApi.getSetup()
      .then((response) => {
        if (!isMounted) {
          return;
        }
        setAvailableModels(response.data.valid_models);
        const firstModel = response.data.valid_models[0]?.value || "";
        setSelectedModel((prev) => prev || firstModel);
        setPersonaModel((prev) => prev || firstModel);
      })
      .catch((err) => {
        if (isMounted) {
          setError(getApiErrorMessage(err, "Failed to load valid models."));
        }
      });
    return () => {
      isMounted = false;
    };
  }, [open]);

  const manualQuestionCount = useMemo(
    () => manualQuestions.split("\n").filter((l) => l.trim()).length,
    [manualQuestions]
  );

  // Fetch existing approved personas when entering select_personas flow
  useEffect(() => {
    if (step === "select_personas" && existingPersonas.length === 0) {
      personaApi.list(targetId).then((res) => {
        const approved = res.data.filter((p) => p.status === "approved");
        setExistingPersonas(approved);
        setSelectedExistingIds([]);
      });
    }
  }, [existingPersonas.length, step, targetId]);

  const handleToggleReject = (personaId: number) => {
    setRejectedPersonaIds((prev) => {
      const newSet = new Set(prev);
      if (newSet.has(personaId)) newSet.delete(personaId);
      else newSet.add(personaId);
      return newSet;
    });
  };

  const handleGenerateQuestions = async () => {
    const newSelectedIds = personaGen.personas
      .filter((p) => !rejectedPersonaIds.has(p.id))
      .map((p) => p.id);
    const allSelectedIds = [...newSelectedIds, ...selectedExistingIds];

    if (allSelectedIds.length === 0) {
      setError("Please select at least one persona.");
      return;
    }

    const languageCount = languages.length || 1;
    if (numQuestions < allSelectedIds.length * languageCount) {
      setError(
        languageCount > 1
          ? `You selected ${allSelectedIds.length} personas across ${languageCount} languages but requested ${numQuestions} questions. Use at least ${allSelectedIds.length * languageCount} questions, or reduce personas/languages.`
          : `You selected ${allSelectedIds.length} personas but requested ${numQuestions} questions. Use at least ${allSelectedIds.length} questions or select fewer personas.`
      );
      return;
    }

    setGeneratingQuestions(true);
    setError(null);

    try {
      // Approve new selected personas
      if (newSelectedIds.length > 0) {
        await personaApi.bulkApprove(newSelectedIds);
      }

      // Reject new rejected personas in parallel
      if (rejectedPersonaIds.size > 0) {
        await Promise.all([...rejectedPersonaIds].map((id) => personaApi.reject(id)));
      }

      const jobResponse = await jobApi.createQuestionJob(targetId, {
        count_requested: numQuestions,
        persona_ids: allSelectedIds,
        input_style: inputStyle,
        model_used: selectedModel || undefined,
        languages: languages.length > 0 ? languages : undefined,
      });

      if (onJobLaunched) {
        onJobLaunched(jobResponse.data.id);
      }
      handleClose();
    } catch (err) {
      console.error("Failed to generate questions:", err);
      setError("Failed to generate questions. Please try again.");
      setGeneratingQuestions(false);
    }
  };

  const handleFileUpload = async () => {
    if (!uploadFile) return;
    setUploading(true);
    setError(null);
    try {
      await questionApi.upload(targetId, uploadFile);
      handleClose();
      if (onQuestionsUploaded) {
        await onQuestionsUploaded();
      } else {
        onSuccess();
      }
    } catch (err) {
      console.error("Failed to upload questions:", err);
      setError(getApiErrorMessage(err, "Failed to upload questions. Please check the file format and try again."));
      setUploading(false);
    }
  };

  const handleManualSubmit = async () => {
    const lines = manualQuestions
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l.length > 0);
    if (lines.length === 0) {
      setError("Please enter at least one question.");
      return;
    }

    setUploading(true);
    setError(null);
    try {
      const jsonContent = JSON.stringify(lines.map((text) => ({ question: text })));
      const blob = new Blob([jsonContent], { type: "application/json" });
      const file = new File([blob], "manual_questions.json", { type: "application/json" });
      await questionApi.upload(targetId, file);
      handleClose();
      if (onQuestionsUploaded) {
        await onQuestionsUploaded();
      } else {
        onSuccess();
      }
    } catch (err) {
      console.error("Failed to submit questions:", err);
      setError(getApiErrorMessage(err, "Failed to submit questions. Please try again."));
      setUploading(false);
    }
  };

  const handleClose = () => {
    onClose();
    setTimeout(() => {
      setStep("choose_mode");
      setSelectedMode(null);
      setError(null);
      personaGen.reset();
      personaEdit.reset();
      setRejectedPersonaIds(new Set());
      setExistingPersonas([]);
      setSelectedExistingIds([]);
      setNumQuestions(30);
      setInputStyle(InputStyle.BRIEF);
      setLanguages(["English"]);
      setAvailableModels([]);
      setSelectedModel("");
      setPersonaModel("");
      setGeneratingQuestions(false);
      setUploadFile(null);
      setUploading(false);
      setManualQuestions("");
    }, 200);
  };

  const combinedError = error;
  const generateFlowStepIndex =
    step === "generate_personas" ? 0 : step === "configure_questions" ? 1 : -1;
  const newSelectedCount = personaGen.personas.length - rejectedPersonaIds.size;
  const selectedPersonaCount = step === "select_personas" ? selectedExistingIds.length : newSelectedCount;
  const languageCount = languages.length || 1;
  const minRequiredQuestions = selectedPersonaCount * languageCount;
  const hasInsufficientQuestions = selectedPersonaCount > 0 && numQuestions < minRequiredQuestions;
  const countValidationMessage = hasInsufficientQuestions
    ? languageCount > 1
      ? `You selected ${selectedPersonaCount} persona${selectedPersonaCount !== 1 ? "s" : ""} across ${languageCount} languages but requested ${numQuestions} question${numQuestions !== 1 ? "s" : ""}. Use at least ${minRequiredQuestions} questions (one per persona per language), or reduce personas/languages.`
      : `You selected ${selectedPersonaCount} persona${selectedPersonaCount !== 1 ? "s" : ""} but requested ${numQuestions} question${numQuestions !== 1 ? "s" : ""}. Use at least ${selectedPersonaCount} question${selectedPersonaCount !== 1 ? "s" : ""} or select fewer personas.`
    : null;

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="md" fullWidth>
      <DialogTitle sx={{ pb: generateFlowStepIndex >= 0 ? 0 : undefined }}>
        <Box display="flex" justifyContent="space-between" alignItems="center">
          {generateFlowStepIndex >= 0 ? (
            <Box sx={{ visibility: "hidden", flex: 1 }} />
          ) : (
            <Typography variant="h6">
              {step === "choose_mode" && "Add Questions"}
              {step === "upload_file" && "Upload Questions File"}
              {step === "upload_manual" && "Type Questions"}
              {step === "select_personas" && "Use Existing Personas"}
              {step === "generating" && "Generating Questions..."}
            </Typography>
          )}
          <IconButton onClick={handleClose} size="small">
            <IconX {...actionIconProps} />
          </IconButton>
        </Box>
      </DialogTitle>

      {generateFlowStepIndex >= 0 && (
        <Box sx={{ display: "flex", justifyContent: "center", pt: 2, pb: 1.5, }}>
          <Box sx={{ display: "flex", alignItems: "flex-start", position: "relative", width: 340 }}>
            {/* Connector line aligned to circle centers */}
            <Box sx={{
              position: "absolute",
              top: "calc(0.65rem + 24px)",
              left: "25%",
              right: "25%",
              height: "2px",
              bgcolor: generateFlowStepIndex > 0 ? "primary.main" : "grey.300",
              transition: "background-color 300ms ease",
            }} />
            {GENERATE_FLOW_STEPS.map((s, idx) => {
              const isActive = generateFlowStepIndex === idx;
              const isComplete = generateFlowStepIndex > idx;
              return (
                <Box key={s.number} sx={{ flex: 1, display: "flex", flexDirection: "column", alignItems: "center", gap: 0.5, position: "relative", zIndex: 1 }}>
                  <Typography variant="caption" sx={{ textTransform: "uppercase", letterSpacing: 0.6, color: isActive ? "primary.main" : isComplete ? "primary.light" : "text.disabled", fontWeight: 600, fontSize: "0.65rem" }}>
                    {s.eyebrow}
                  </Typography>
                  <Box sx={{
                    width: 28, height: 28, borderRadius: "50%",
                    display: "flex", alignItems: "center", justifyContent: "center",
                    bgcolor: isActive || isComplete ? "primary.main" : "background.paper",
                    color: isActive || isComplete ? "primary.contrastText" : "text.disabled",
                    border: "2px solid",
                    borderColor: isActive || isComplete ? "primary.main" : "grey.300",
                    fontSize: "0.75rem", fontWeight: 700,
                    boxShadow: isActive ? `0 0 0 3px ${alpha("#1d2766", 0.14)}` : "none",
                    transition: "all 300ms ease",
                  }}>
                    {isComplete ? <IconCheck size={14} stroke={2.5} /> : s.number}
                  </Box>
                  <Typography variant="caption" sx={{ fontWeight: isActive ? 700 : 500, color: isActive ? "text.primary" : isComplete ? "primary.light" : "text.secondary", whiteSpace: "nowrap", transition: "color 300ms ease" }}>
                    {s.title}
                  </Typography>
                </Box>
              );
            })}
          </Box>
        </Box>
      )}

      <DialogContent>
        {combinedError && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {combinedError}
          </Alert>
        )}
        {countValidationMessage && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            {countValidationMessage}
          </Alert>
        )}

        {generateFlowStepIndex >= 0 && (
          <Box textAlign="center" sx={{ mb: 2, mt: 1 }}>
            <Typography variant="h6" fontWeight={700}>
              {step === "generate_personas" ? "Select Personas" : "Configure Questions"}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
              {step === "generate_personas"
                ? "Choose how you'd like to add personas for this target."
                : `Configure how questions will be generated from the ${newSelectedCount} selected persona${newSelectedCount !== 1 ? "s" : ""}.`}
            </Typography>
          </Box>
        )}

        {/* Step: Choose mode */}
        {step === "choose_mode" && (
          <Box
            display="flex"
            flexDirection="column"
            alignItems="center"
            justifyContent="center"
            py={4}
            gap={3}
          >
            <Typography variant="body1" color="text.secondary" textAlign="center" sx={{ maxWidth: 500 }}>
              Generate questions from personas using AI, or upload your own.
            </Typography>
            <svg width="0" height="0" style={{ position: "absolute" }}>
                <defs>
                  <linearGradient id="modal-icon-gradient" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stopColor="#0d1433" />
                    <stop offset="100%" stopColor="#ff2060" />
                  </linearGradient>
                </defs>
              </svg>
            <Box display="flex" gap={3} mt={2} alignItems="stretch">
              <Card
                data-testid={TESTIDS.GENERATE_EVALS_CARD_GENERATE}
                sx={{
                  width: 250,
                  minHeight: "21vh",
                  cursor: "pointer",
                  transition: "all 0.2s",
                  boxShadow: "none",
                  border: selectedMode === "generate" ? "2px solid" : "2px solid #E0E0E0",
                  borderColor: selectedMode === "generate" ? "primary.main" : "#E0E0E0",
                  opacity: selectedMode === "upload" ? 0.4 : 1,
                  pointerEvents: selectedMode === "upload" ? "none" : "auto",
                  "& .card-icon svg": { transition: "stroke 0.3s ease" },
                  "&:hover": {
                    transform: selectedMode === "upload" ? "none" : "translateY(-4px)",
                    "& .card-icon svg": { stroke: "url(#modal-icon-gradient) #1d2766" },
                  },
                }}
                onClick={() => setSelectedMode("generate")}
              >
                <CardContent sx={{ textAlign: "center", py: 4 }}>
                  <Box className="card-icon" sx={{ color: "primary.main", mb: 2, display: "flex", justifyContent: "center" }}><IconSparkles size={48} stroke={1.8} /></Box>
                  <Typography variant="h6" fontWeight={600} gutterBottom>
                    Generate from Personas
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Select or create personas, then AI generates targeted questions
                  </Typography>
                </CardContent>
                <Collapse in={selectedMode === "generate"} timeout={300}>
                  <Box sx={{ px: 2, pb: 2, display: "flex", flexDirection: "column", gap: 1 }}>
                    <Button
                      variant="outlined"
                      startIcon={<IconSparkles {...actionIconProps} />}
                      onClick={(e) => { e.stopPropagation(); setStep("generate_personas"); }}
                      fullWidth
                    >
                      Generate New Personas
                    </Button>
                    <Button
                      variant="outlined"
                      startIcon={<IconUsersGroup {...actionIconProps} />}
                      onClick={(e) => { e.stopPropagation(); setStep("select_personas"); }}
                      fullWidth
                    >
                      Use Existing Personas
                    </Button>
                  </Box>
                </Collapse>
              </Card>
              <Card
                data-testid={TESTIDS.GENERATE_EVALS_CARD_UPLOAD}
                sx={{
                  width: 250,
                  minHeight: "21vh",
                  cursor: "pointer",
                  transition: "all 0.2s",
                  boxShadow: "none",
                  border: selectedMode === "upload" ? "2px solid" : "2px solid #E0E0E0",
                  borderColor: selectedMode === "upload" ? "primary.main" : "#E0E0E0",
                  opacity: selectedMode === "generate" ? 0.4 : 1,
                  pointerEvents: selectedMode === "generate" ? "none" : "auto",
                  "& .card-icon svg": { transition: "stroke 0.3s ease" },
                  "&:hover": {
                    transform: selectedMode === "generate" ? "none" : "translateY(-4px)",
                    "& .card-icon svg": { stroke: "url(#modal-icon-gradient) #1d2766" },
                  },
                }}
                onClick={() => setSelectedMode("upload")}
              >
                <CardContent sx={{ textAlign: "center", py: 4, height: "auto" }}>
                  <Box className="card-icon" sx={{ color: "primary.main", mb: 2, display: "flex", justifyContent: "center" }}><IconUpload size={48} stroke={1.8} /></Box>
                  <Typography variant="h6" fontWeight={600} gutterBottom>
                    Upload
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Upload a file or manually type your own questions
                  </Typography>
                </CardContent>
                <Collapse in={selectedMode === "upload"} timeout={300}>
                  <Box sx={{ px: 2, pb: 2, display: "flex", flexDirection: "column", gap: 1 }}>
                    <Button
                      variant="outlined"
                      startIcon={<IconUpload {...actionIconProps} />}
                      onClick={(e) => { e.stopPropagation(); setStep("upload_file"); }}
                      fullWidth
                    >
                      Upload File
                    </Button>
                    <Button
                      variant="outlined"
                      startIcon={<IconTypography {...actionIconProps} />}
                      onClick={(e) => { e.stopPropagation(); setStep("upload_manual"); }}
                      fullWidth
                    >
                      Type Questions
                    </Button>
                  </Box>
                </Collapse>
              </Card>
            </Box>
          </Box>
        )}

        {/* Step: File upload */}
        {step === "upload_file" && (
          <Box py={3}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
              Upload a CSV, JSON, or Excel file containing your questions.
              The file must have a &quot;question&quot; field. Optional fields: id, persona, type, scope.
            </Typography>

            <Box
              sx={{
                border: "2px dashed",
                borderColor: uploadFile ? "primary.main" : "grey.300",
                borderRadius: 2,
                p: 4,
                textAlign: "center",
                backgroundColor: uploadFile ? "primary.50" : "grey.50",
                cursor: "pointer",
                transition: "all 0.2s",
                "&:hover": {
                  borderColor: "primary.main",
                  backgroundColor: "primary.50",
                },
              }}
              onClick={() => document.getElementById("file-upload-input")?.click()}
            >
              <input
                id="file-upload-input"
                type="file"
                accept=".csv,.json,.xlsx,.xls"
                style={{ display: "none" }}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    setUploadFile(file);
                    setError(null);
                  }
                }}
              />
              <Box sx={{ color: uploadFile ? "primary.main" : "grey.400", mb: 1, display: "flex", justifyContent: "center" }}><IconUpload size={48} stroke={1.8} /></Box>
              <Typography variant="body1" fontWeight={600} gutterBottom>
                {uploadFile ? uploadFile.name : "Click to select a file"}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Supported formats: CSV, JSON, Excel (.xlsx, .xls)
              </Typography>
            </Box>

            {uploading && (
              <Box display="flex" alignItems="center" justifyContent="center" gap={2} mt={3}>
                <CircularProgress size={24} />
                <Typography variant="body2" color="text.secondary">
                  Uploading questions and checking for duplicates...
                </Typography>
              </Box>
            )}
          </Box>
        )}

        {/* Step: Manually type questions */}
        {step === "upload_manual" && (
          <Box py={3}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Enter your questions below, one per line.
            </Typography>
            <TextField
              multiline
              rows={10}
              fullWidth
              placeholder={"What are the leave policies?\nHow do I submit a claim?\nWho do I contact for IT support?"}
              value={manualQuestions}
              onChange={(e) => setManualQuestions(e.target.value)}
            />
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              {manualQuestionCount} question{manualQuestionCount !== 1 ? "s" : ""}
            </Typography>
          </Box>
        )}

        {/* Step: Generate from Personas */}
        {step === "generate_personas" && (
          <PersonaGenerationPanel
            availableModels={availableModels}
            selectedModel={personaModel}
            onModelChange={setPersonaModel}
            personaGen={personaGen}
            personaEdit={personaEdit}
            rejectedIds={rejectedPersonaIds}
            onToggleReject={handleToggleReject}
            onSetRejectedIds={setRejectedPersonaIds}
          />
        )}

        {/* Step: Configure Questions */}
        {step === "configure_questions" && (
          <Box
            display="flex"
            flexDirection="column"
            alignItems="center"
            justifyContent="center"
            py={2}
            minHeight={160}
          >
            <Box
              display="flex"
              gap={2}
              alignItems="flex-start"
              flexWrap="wrap"
              sx={{
                width: "100%",
                p: 2.5,
                borderRadius: 2.5,
                border: "1px solid",
                borderColor: "divider",
                bgcolor: "grey.50",
              }}
            >
              <TextField
                label="Number of questions"
                type="number"
                value={numQuestions}
                onChange={(e) => {
                  const val = parseInt(e.target.value);
                  if (!isNaN(val) && val > 0 && val <= 200) setNumQuestions(val);
                }}
                size="small"
                sx={{ width: 180 }}
                slotProps={{ htmlInput: { min: 1, max: 200 } }}
              />
              <TextField
                select
                label="Generation Model"
                size="small"
                sx={{ flex: 1, minWidth: 220 }}
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                helperText={availableModels.length === 0 ? "No valid providers configured yet." : undefined}
                inputProps={{ "data-testid": TESTIDS.GENERATION_MODEL_SELECTOR }}
              >
                {availableModels.length === 0 ? (
                  <MenuItem value="" disabled>No valid models available</MenuItem>
                ) : (
                  availableModels.map((model) => (
                    <MenuItem key={model.value} value={model.value}>
                      {model.provider_name}: {model.label}
                    </MenuItem>
                  ))
                )}
              </TextField>
              <TextField
                select
                label="Input Style"
                size="small"
                sx={{ width: 160 }}
                value={inputStyle}
                onChange={(e) => setInputStyle(e.target.value as InputStyle)}
              >
                <MenuItem value={InputStyle.BRIEF}>Brief</MenuItem>
                <MenuItem value={InputStyle.REGULAR}>Regular</MenuItem>
                <MenuItem value={InputStyle.DETAILED}>Detailed</MenuItem>
              </TextField>
              <LanguageSelect
                multiple
                label="Languages"
                value={languages}
                onChange={setLanguages}
                helperText="Questions are split evenly across these"
                sx={{ minWidth: 220, flex: 1 }}
                testId={TESTIDS.GENERATION_LANGUAGE_SELECTOR}
              />
            </Box>
          </Box>
        )}

        {/* Step: Use Existing Personas */}
        {step === "select_personas" && (
          <>
            <Box mb={3}>
              <Box display="flex" justifyContent="space-between" alignItems="center" mb={1.5}>
                <Typography variant="body2" color="text.secondary">
                  Select which existing personas to generate questions for.
                </Typography>
                <Button
                  size="small"
                  onClick={() =>
                    setSelectedExistingIds(
                      selectedExistingIds.length === existingPersonas.length
                        ? []
                        : existingPersonas.map((p) => p.id)
                    )
                  }
                  sx={{ textTransform: "none", fontSize: "0.75rem", whiteSpace: "nowrap" }}
                >
                  {selectedExistingIds.length === existingPersonas.length ? "Deselect All" : "Select All"}
                </Button>
              </Box>
              <Box sx={{ maxHeight: 400, overflow: "auto", display: "flex", flexDirection: "column", gap: 1 }}>
                {existingPersonas.map((p) => {
                  const selected = selectedExistingIds.includes(p.id);
                  return (
                    <Box
                      key={p.id}
                      onClick={() =>
                        setSelectedExistingIds((prev) =>
                          selected ? prev.filter((id) => id !== p.id) : [...prev, p.id]
                        )
                      }
                      sx={{
                        display: "flex",
                        alignItems: "flex-start",
                        gap: 1.5,
                        p: 2,
                        borderRadius: 2,
                        border: "1px solid",
                        borderColor: selected ? "primary.light" : "grey.200",
                        bgcolor: selected ? alpha("#4861b6", 0.06) : "background.paper",
                        cursor: "pointer",
                        transition: "all 0.15s",
                        "&:hover": { borderColor: "primary.light", bgcolor: alpha("#4861b6", 0.03) },
                      }}
                    >
                      <Checkbox checked={selected} size="small" sx={{ mt: -0.5 }} />
                      <Box sx={{ flex: 1, minWidth: 0 }}>
                        <Box display="flex" alignItems="center" gap={1} mb={0.5}>
                          <Typography variant="body2" fontWeight={600}>{p.title}</Typography>
                          <Chip
                            label={getSourceChip(p.source).label}
                            size="small"
                            variant="outlined"
                            sx={{ height: 20, fontSize: 10, ...getSourceChip(p.source) }}
                          />
                        </Box>
                        {p.info && (
                          <Typography variant="body2" color="text.secondary" sx={{
                            display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden", mb: 0.5,
                          }}>
                            {p.info}
                          </Typography>
                        )}
                        <Box display="flex" gap={2}>
                          {p.style && (
                            <Typography variant="caption" color="text.disabled">
                              <strong>Style:</strong> {p.style}
                            </Typography>
                          )}
                          {p.use_case && (
                            <Typography variant="caption" color="text.disabled">
                              <strong>Use case:</strong> {p.use_case}
                            </Typography>
                          )}
                        </Box>
                      </Box>
                    </Box>
                  );
                })}
              </Box>
            </Box>

            <Box sx={{ borderTop: 1, borderColor: "divider", pt: 3, mt: 1 }}>
              <Typography variant="subtitle2" fontWeight={600} sx={{ mb: 2 }}>
                Generation Settings
              </Typography>
              <Box display="flex" gap={2} alignItems="flex-start" flexWrap="wrap">
                <TextField
                  label="Number of questions"
                  type="number"
                  value={numQuestions}
                  onChange={(e) => {
                    const val = parseInt(e.target.value);
                    if (!isNaN(val) && val > 0 && val <= 200) setNumQuestions(val);
                  }}
                  size="small"
                  sx={{ width: 180 }}
                  slotProps={{ htmlInput: { min: 1, max: 200 } }}
                />
                <TextField
                  select
                  label="Generation Model"
                  size="small"
                  sx={{ minWidth: 280 }}
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  helperText={availableModels.length === 0 ? "No valid models available" : undefined}
                >
                  {availableModels.length === 0 ? (
                    <MenuItem value="" disabled>No valid models available</MenuItem>
                  ) : (
                    availableModels.map((model) => (
                      <MenuItem key={model.value} value={model.value}>
                        {model.provider_name}: {model.label}
                      </MenuItem>
                    ))
                  )}
                </TextField>
                <TextField
                  select
                  label="Input Style"
                  size="small"
                  sx={{ width: 160 }}
                  value={inputStyle}
                  onChange={(e) => setInputStyle(e.target.value as InputStyle)}
                >
                  <MenuItem value={InputStyle.BRIEF}>Brief</MenuItem>
                  <MenuItem value={InputStyle.REGULAR}>Regular</MenuItem>
                  <MenuItem value={InputStyle.DETAILED}>Detailed</MenuItem>
                </TextField>
                <LanguageSelect
                  multiple
                  label="Languages"
                  value={languages}
                  onChange={setLanguages}
                  helperText="Questions are split evenly across these"
                  sx={{ minWidth: 220, flex: 1 }}
                  testId={TESTIDS.GENERATION_LANGUAGE_SELECTOR}
                />
              </Box>
            </Box>
          </>
        )}
      </DialogContent>

      {/* Actions for generate_personas */}
      {step === "generate_personas" && (
        <DialogActions>
          <Button onClick={() => setStep("choose_mode")} disabled={personaGen.loading}>
            Back
          </Button>
          <Button
            onClick={() => setStep("configure_questions")}
            variant="contained"
            disabled={personaGen.loading || newSelectedCount === 0}
          >
            Next: Configure Questions
          </Button>
        </DialogActions>
      )}

      {/* Actions for configure_questions */}
      {step === "configure_questions" && (
        <DialogActions>
          <Button onClick={() => setStep("generate_personas")} disabled={generatingQuestions}>
            Back
          </Button>
          <Button
            onClick={handleGenerateQuestions}
            variant="contained"
            disabled={generatingQuestions || newSelectedCount === 0 || hasInsufficientQuestions || availableModels.length === 0}
            startIcon={generatingQuestions ? <CircularProgress size={20} /> : undefined}
          >
            {generatingQuestions
              ? "Launching..."
              : `Generate ${numQuestions} Questions (${newSelectedCount} persona${newSelectedCount !== 1 ? "s" : ""})`}
          </Button>
        </DialogActions>
      )}

      {/* Actions for select_personas */}
      {step === "select_personas" && (
        <DialogActions>
          <Button onClick={() => setStep("choose_mode")} disabled={generatingQuestions}>
            Back
          </Button>
          <Button
            onClick={handleGenerateQuestions}
            variant="contained"
            disabled={generatingQuestions || selectedExistingIds.length === 0 || hasInsufficientQuestions || availableModels.length === 0}
            startIcon={generatingQuestions ? <CircularProgress size={20} /> : undefined}
          >
            {generatingQuestions
              ? "Launching..."
              : `Generate ${numQuestions} Questions (${selectedExistingIds.length} persona${selectedExistingIds.length !== 1 ? "s" : ""})`}
          </Button>
        </DialogActions>
      )}

      {/* Actions for file upload */}
      {step === "upload_file" && (
        <DialogActions>
          <Button onClick={() => setStep("choose_mode")} disabled={uploading}>
            Back
          </Button>
          <Button
            onClick={handleFileUpload}
            variant="contained"
            disabled={!uploadFile || uploading}
            startIcon={uploading ? <CircularProgress size={20} /> : <IconUpload {...actionIconProps} />}
          >
            {uploading ? "Uploading..." : "Upload"}
          </Button>
        </DialogActions>
      )}

      {/* Actions for manual type */}
      {step === "upload_manual" && (
        <DialogActions>
          <Button onClick={() => setStep("choose_mode")} disabled={uploading}>
            Back
          </Button>
          <Button
            onClick={handleManualSubmit}
            variant="contained"
            disabled={uploading || manualQuestionCount === 0}
            startIcon={uploading ? <CircularProgress size={20} /> : undefined}
          >
            {uploading
              ? "Submitting..."
              : `Submit ${manualQuestionCount} Question${manualQuestionCount !== 1 ? "s" : ""}`}
          </Button>
        </DialogActions>
      )}
    </Dialog>
  );
}
